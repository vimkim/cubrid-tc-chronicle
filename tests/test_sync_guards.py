import contextlib
import copy
import io
import json
import os
import socket
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from test_chronicle import ReplayStore, run_metadata, sample

from chronicle.cli import main
from chronicle.collection import Collector
from chronicle.storage import REVISIT_SETTLED, Index


def _completed_run(run_id, *, attempt=1, created_at, updated_at, status="completed"):
    meta = run_metadata(run_id, attempt=attempt, created=created_at)
    meta["status"] = status
    meta["updated_at"] = updated_at
    return meta


def _shard_jobs(suite="sql", *, attempt=1, completed_at="2026-10-15T12:00:00Z", status="completed"):
    return [
        {
            "name": f"{suite} / shard {suite} 00",
            "run_attempt": attempt,
            "id": attempt * 100,
            "status": status,
            "conclusion": "failure" if status == "completed" else None,
            "completed_at": completed_at if status == "completed" else None,
        }
    ]


class _CountingStore(ReplayStore):
    def __init__(self, bundle, *, unreachable=False):
        super().__init__(bundle)
        self.unreachable = unreachable
        self.calls = []

    def fetch(self, path):
        self.calls.append(path)
        if self.unreachable:
            return None, "source_unreachable"
        return super().fetch(path)


class _MultiRunGitHub:
    def __init__(self, runs_by_id, jobs_by_id):
        self.runs_by_id = runs_by_id
        self.jobs_by_id = jobs_by_id
        self.requests = []

    def discover(self, repository, since, until):
        self.requests.append(("discover", since, until))
        return [copy.deepcopy(r) for r in self.runs_by_id.values()]

    def get(self, endpoint):
        self.requests.append(("get", endpoint))
        run_id = int(endpoint.rsplit("/", 1)[1])
        return copy.deepcopy(self.runs_by_id[run_id])

    def pages(self, endpoint, key):
        self.requests.append(("pages", endpoint))
        parts = endpoint.split("/")
        run_id = int(parts[parts.index("runs") + 1])
        attempt = int(parts[parts.index("attempts") + 1])
        return [copy.deepcopy(j) for j in self.jobs_by_id[run_id] if j["run_attempt"] == attempt]


class SyncOptimizationTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = Path(self._dir.name)
        self.index = Index(self.path, writable=True)
        self.addCleanup(self.index.__exit__)

    def test_window_sync_skips_unchanged_completed_runs(self):
        recent = (
            (datetime.now(UTC) - timedelta(hours=2))
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
        run = _completed_run(1, created_at=recent, updated_at=recent)
        github = _MultiRunGitHub({1: run}, {1: _shard_jobs("sql", completed_at=recent)})
        store = _CountingStore(sample(1, at=recent))
        collector = Collector(self.index, github, store, suites=("sql",))

        first = collector.sync(since="2026-10-01", revisit_limit=0)
        self.assertEqual((first["runs"], first["skipped_unchanged"]), (1, 0))
        self.assertGreater(len(store.calls), 0)

        github.requests.clear()
        store.calls.clear()
        second = collector.sync(since="2026-10-01", revisit_limit=0)
        self.assertEqual((second["runs"], second["skipped_unchanged"]), (0, 1))
        self.assertEqual([r[0] for r in github.requests], ["discover"])
        self.assertEqual(store.calls, [])

        forced = collector.sync(since="2026-10-01", revisit_limit=0, force=True)
        self.assertEqual((forced["runs"], forced["skipped_unchanged"]), (1, 0))
        self.assertTrue(any(r[0] == "get" for r in github.requests))

        github.requests.clear()
        explicit = collector.sync(run_ids=[1], revisit_limit=0)
        self.assertEqual(explicit["runs"], 1)
        self.assertTrue(any(r[0] == "get" for r in github.requests))

    def test_window_sync_recollects_when_updated_at_or_attempt_changes(self):
        t0 = "2026-10-15T10:00:00Z"
        t1 = "2026-10-15T11:00:00Z"
        run = _completed_run(1, attempt=1, created_at=t0, updated_at=t0)
        github = _MultiRunGitHub({1: run}, {1: _shard_jobs("sql", attempt=1, completed_at=t0)})
        collector = Collector(self.index, github, _CountingStore(sample(1)), suites=("sql",))
        collector.sync(since="2026-10-15", until="2026-10-15", revisit_limit=0)

        run["updated_at"] = t1
        res1 = collector.sync(since="2026-10-15", until="2026-10-15", revisit_limit=0)
        self.assertEqual((res1["runs"], res1["skipped_unchanged"]), (1, 0))

        run["run_attempt"] = 2
        github.jobs_by_id[1].append(_shard_jobs("sql", attempt=2, completed_at=t1)[0])
        res2 = collector.sync(since="2026-10-15", until="2026-10-15", revisit_limit=0)
        self.assertEqual((res2["runs"], res2["skipped_unchanged"]), (1, 0))

    def test_window_sync_recollects_when_new_suite_added(self):
        t0 = "2026-10-15T10:00:00Z"
        run = _completed_run(1, created_at=t0, updated_at=t0)
        jobs = _shard_jobs("sql", completed_at=t0) + _shard_jobs("shell", completed_at=t0)
        github = _MultiRunGitHub({1: run}, {1: jobs})

        Collector(self.index, github, _CountingStore(sample(1, suite="sql")), suites=("sql",)).sync(
            since="2026-10-15", until="2026-10-15", revisit_limit=0
        )
        res = Collector(
            self.index, github, _CountingStore(sample(1, suite="shell")), suites=("shell",)
        ).sync(since="2026-10-15", until="2026-10-15", revisit_limit=0)
        self.assertEqual((res["runs"], res["skipped_unchanged"]), (1, 0))

    def test_window_sync_recollects_when_source_unreachable_recorded(self):
        t0 = "2026-10-15T10:00:00Z"
        run = _completed_run(1, created_at=t0, updated_at=t0)
        github = _MultiRunGitHub({1: run}, {1: _shard_jobs("sql", completed_at=t0)})

        Collector(
            self.index, github, _CountingStore(sample(1), unreachable=True), suites=("sql",)
        ).sync(since="2026-10-15", until="2026-10-15", revisit_limit=0)

        res = Collector(self.index, github, _CountingStore(sample(1)), suites=("sql",)).sync(
            since="2026-10-15", until="2026-10-15", revisit_limit=0
        )
        self.assertEqual((res["runs"], res["skipped_unchanged"]), (1, 0))

    def test_completed_old_run_retires_from_revisit_queue(self):
        old_ts = (
            (datetime.now(UTC) - timedelta(hours=72))
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
        recent_ts = (
            (datetime.now(UTC) - timedelta(hours=2))
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
        runs = {
            1: _completed_run(1, created_at=old_ts, updated_at=old_ts, status="completed"),
            2: _completed_run(2, created_at=recent_ts, updated_at=recent_ts, status="completed"),
            3: _completed_run(3, created_at=old_ts, updated_at=old_ts, status="in_progress"),
            4: _completed_run(4, created_at=old_ts, updated_at=old_ts, status="completed"),
        }
        jobs = {
            1: _shard_jobs("sql", completed_at=old_ts),
            2: _shard_jobs("sql", completed_at=recent_ts),
            3: _shard_jobs("sql", status="in_progress"),
            4: _shard_jobs("sql", completed_at=old_ts),
        }
        github = _MultiRunGitHub(runs, jobs)

        # First import sets initial revisit (+15m).
        Collector(self.index, github, _CountingStore(sample(1)), suites=("sql",)).sync(
            run_ids=[1, 2, 3], revisit_limit=0
        )
        # Revisit runs 1..3: run 1 retires, run 2 stays due in ~12h, run 3 stays due in ~15m.
        with self.index.db:
            self.index.db.execute("UPDATE run SET revisit_at='2000-01-01T00:00:00Z'")
        Collector(self.index, github, _CountingStore(sample(1)), suites=("sql",)).sync(
            revisit_limit=10
        )

        # Run 4 hits source_unreachable on revisit -> scheduled for +1h retry instead of settling.
        Collector(
            self.index, github, _CountingStore(sample(4), unreachable=True), suites=("sql",)
        ).sync(run_ids=[4], revisit_limit=0)
        with self.index.db:
            self.index.db.execute("UPDATE run SET revisit_at='2000-01-01T00:00:00Z' WHERE run_id=4")
        Collector(
            self.index, github, _CountingStore(sample(4), unreachable=True), suites=("sql",)
        ).sync(revisit_limit=10)

        revisits = dict(self.index.db.execute("SELECT run_id, revisit_at FROM run").fetchall())
        self.assertEqual(revisits[1], REVISIT_SETTLED)
        self.assertNotEqual(revisits[2], REVISIT_SETTLED)
        self.assertNotEqual(revisits[3], REVISIT_SETTLED)
        self.assertNotEqual(revisits[4], REVISIT_SETTLED)

    def test_layout_5_migration_retires_settled_revisits(self):
        old_ts = (
            (datetime.now(UTC) - timedelta(hours=72))
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
        recent_ts = (
            (datetime.now(UTC) - timedelta(hours=2))
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
        for run_id, status, updated_at in (
            (1, "completed", old_ts),
            (2, "completed", recent_ts),
            (3, "in_progress", old_ts),
            (4, "completed", old_ts),
        ):
            run = _completed_run(
                run_id, created_at=updated_at, updated_at=updated_at, status=status
            )
            run["jobs"] = _shard_jobs("sql", completed_at=updated_at)
            self.index.record_run(run, "2026-10-16T00:00:00Z")
        self.index.availability("CUBRID/cubrid", 4, "sql", "plan/plan.tsv", "source_unreachable")
        with self.index.db:
            self.index.db.execute("UPDATE meta SET value='4' WHERE key='layout'")

        result = self.index.migrate()
        self.assertTrue(result["migrated"])
        self.assertEqual(result["layout"], 5)
        self.assertEqual(result["retired_revisits"], 1)
        revisits = dict(self.index.db.execute("SELECT run_id, revisit_at FROM run").fetchall())
        self.assertEqual(revisits[1], REVISIT_SETTLED)
        self.assertNotEqual(revisits[2], REVISIT_SETTLED)
        self.assertNotEqual(revisits[3], REVISIT_SETTLED)
        self.assertNotEqual(revisits[4], REVISIT_SETTLED)

    def test_if_locked_skip_exits_zero_when_writer_locked(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--data-dir", str(self.path), "sync-data", "--if-locked-skip", "--json"])
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertEqual(
            json.loads(out.getvalue()),
            {"schema_version": 1, "skipped": True, "reason": "writer_locked"},
        )

        out2, err2 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
            code2 = main(["--data-dir", str(self.path), "sync-data", "--json"])
        self.assertEqual((code2, err2.getvalue()), (2, ""))
        self.assertEqual(json.loads(out2.getvalue())["error"], "operational_error")

    def test_only_host_and_tcc_sync_host_guard(self):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch("chronicle.collection.Collector.sync") as sync_mock,
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = main(
                [
                    "--data-dir",
                    str(self.path),
                    "sync-data",
                    "--only-host",
                    "definitely-other-host",
                    "--json",
                ]
            )
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertFalse(sync_mock.called)
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["skipped"])
        self.assertEqual(payload["reason"], "host_mismatch")

        with tempfile.TemporaryDirectory() as other_dir:
            out2, err2 = io.StringIO(), io.StringIO()
            with (
                patch.dict(
                    os.environ,
                    {
                        "TCC_SYNC_HOST": socket.gethostname(),
                        "TCC_STORE_URL": "http://example.test",
                    },
                    clear=False,
                ),
                patch("chronicle.cli.Collector.sync", return_value={"runs": 0}) as sync_mock,
                contextlib.redirect_stdout(out2),
                contextlib.redirect_stderr(err2),
            ):
                code2 = main(["--data-dir", other_dir, "sync-data", "--json"])
            self.assertEqual((code2, err2.getvalue()), (0, ""))
            self.assertTrue(sync_mock.called)


if __name__ == "__main__":
    unittest.main()
