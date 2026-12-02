<p align="center"><a href="./README.md">README</a> · <strong>English</strong> · <a href="./ARCHITECTURE.ko.md">한국어</a></p>

# cubrid-tc-chronicle architecture

`cubrid-tc-chronicle` (`cubrid-tcc`, version `0.3.0`) is a zero-dependency Python 3.12+ CLI and read-only HTTP server that indexes CUBRID GitHub Actions (`gha-ci`) testcase outcomes and provenance into a local SQLite WAL database and SHA-256 gzip archive.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/how-it-works-light.svg">
    <img src="./assets/readme/how-it-works-light.svg" width="100%" alt="cubrid-tc-chronicle system architecture diagram">
  </picture>
</p>

## Scope and ecosystem placement

The CUBRID CI tooling splits responsibilities across three tools that read or consume upstream CI evidence:

| Tool | Responsibility | Data sources | Outputs and consumers |
|---|---|---|---|
| `cubrid-ci` | Collects crash-safe, SHA-256-indexed evidence bundles for one exact commit and verifies bundles offline (`verify`) | GitHub Actions (`gha-ci`) and internal CI store | Local commit bundles consumed by engineers and `cubrid-tcr` (`check --ci-attempt`) |
| `cubrid-tc-chronicle` (`cubrid-tcc`) | Indexes multi-run testcase outcomes, PR metadata, and coverage gaps into a local SQLite WAL store; does not ingest `cubrid-ci` bundles | Independently polls GitHub Actions (`gh api`) and fetches shard files from `TCC_STORE_URL` | Offline CLI (`--json` schema v1/v2), read-only web UI (`/api/*`), and subprocess JSON for `cubrid-tcr` |
| `cubrid-tc-registry` (`cubrid-tcr`) | Manages curated failure signatures, JIRA links, notes, known-issue rules, and blocker/unblock verdicts | Consumes both `cubrid-tcc` JSON and `cubrid-ci` suite attempt bundles | Engineers, PR triage, and unblock checks |

`cubrid-tc-chronicle` declares zero third-party runtime dependencies in `pyproject.toml` (`dependencies = []`). Optional groups (`dev` for `ruff`, `browser` for `playwright`) are used only during development and headless UI checks.

## Module and static asset map

| Path | Role | Key symbols |
|---|---|---|
| `src/chronicle/__init__.py` | Package version constant | `__version__ = "0.3.0"` |
| `src/chronicle/models.py` | Shared constants, dataclasses, and CI job-name parser | `PARSER_VERSION`, `SUITES`, `UNSUPPORTED_SUITES`, `SHELL_JUNIT`, `shard_job()`, `Bundle`, `ParsedExecution` |
| `src/chronicle/provenance.py` | Run-level PR number extraction without actor or branch guessing | `run_pull_request()` |
| `src/chronicle/parsing.py` | Pure shard snapshot parser with format-drift and security checks | `canonical_path()`, `properties()`, `parse()` |
| `src/chronicle/storage.py` | Content-addressed gzip archive, SQLite WAL schema, Layout v5 migration, atomic ingest | `SCHEMA_VERSION`, `LAYOUT_VERSION`, `REVISIT_SETTLED`, `Archive`, `Index` |
| `src/chronicle/collection.py` | Bounded GitHub discovery, 6-thread store fetch, revisit and missing queues | `GitHub`, `ResultStore`, `Collector` |
| `src/chronicle/status.py` | Conservative latest verdict and 7-field flakiness assessment | `comparison_context()`, `_independent()`, `_flakiness()`, `assess()` |
| `src/chronicle/query.py` | Read-only query engine, coverage gaps, git ancestry, partial failure index queries | `REFRESHABLE_REASONS`, `Queries`, `HistoryQuery`, `StatusQuery`, `FailuresQuery` |
| `src/chronicle/network.py` | Active Linux network address enumeration via `iproute2` | `interface_addresses()` |
| `src/chronicle/web.py` | Dual-stack read-only HTTP server, Host/Origin checks, token-cookie auth, CSP | `_DualStackServer`, `create_server()`, `serve()` |
| `src/chronicle/cli.py` | Argument parsing, `sync.env` loading, pre-DB guards, exit codes (`0`, `2`, `3`) | `default_data_dir()`, `_read_sync_env()`, `_host_matches()`, `parser()`, `main()` |
| `src/chronicle/static/` | Zero-build single-page web UI served by `web.py` | `index.html`, `app.css`, `app.js` |
| `systemd/` | Hourly background collection service and timer templates | `cubrid-tcc-sync.service`, `cubrid-tcc-sync.timer` |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/architecture/sync-and-query-flow-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/architecture/sync-and-query-flow-light.svg">
    <img src="./assets/architecture/sync-and-query-flow-light.svg" width="100%" alt="cubrid-tc-chronicle sync and query dataflow diagram">
  </picture>
</p>

## Sync and ingestion architecture

### Pre-database guards

`sync-data` enforces two local guards before opening SQLite or contacting GitHub:

1. **Host guard (`--only-host` / `TCC_SYNC_HOST`)**: `_host_matches()` in `src/chronicle/cli.py` compares the configured hostname against `socket.gethostname()` and its short hostname. On mismatch, `sync-data` exits `0` (`host_mismatch`) with no network calls or database writes.
2. **Writer lock (`writer.lock` / `--if-locked-skip`)**: `Index(..., writable=True)` acquires a non-blocking `fcntl.flock(..., LOCK_EX | LOCK_NB)` on `writer.lock`. If another writer holds the lock, `WriterLockedError` is raised; with `--if-locked-skip`, `sync-data` exits `0` (`writer_locked`).

### Discovery, queues, and fast skip

- **Recursive binary-split discovery**: `GitHub.discover()` queries `repos/{repo}/actions/workflows/gha-ci.yml/runs` over closed 1-second UTC `created=lo..hi` windows. When `total_count >= 1000` (GitHub's pagination cap), the window splits in half recursively down to 1-second bounds, deduplicating by `run["id"]`. Complete discoveries populate `discovery`, `discovery_run`, and insert unimported runs into `run_queue`.
- **Missing-run drain (`--missing`)**: `Collector.queued()` orders `run_queue` by `(attempts, created_at, run_id)` so previously unimported runs drain oldest first under `--request-budget`, pushing failed runs to the back via `queue_failed()`. Each run commits independently.
- **Fast skip (`_can_skip_discovered`)**: In a windowed sync without `--force`, completed runs are skipped with zero per-run API calls when `run_summary` matches `status == "completed"`, `has_jobs == 1`, `run_attempt`, and `updated_at`, no `source_unreachable` gap exists, and every suite in `run_shard` has an active `execution` row.
- **Revisit scheduling and 48h settlement**: New or non-completed runs schedule `revisit_at` for `+15m`. Completed runs within `REVISIT_WINDOW` (48 hours) schedule `+12h`. Completed runs whose `updated_at` (or `created_at`) is at least 48 hours old retire to `REVISIT_SETTLED` (`9999-12-31T23:59:59Z`). Failed store fetches or mid-fetch mutations override `revisit_at` to `+1h`.
- **GitHub HTTP 502 fallback**: `GitHub.pages()` shrinks `per_page` from `100` to `50` to `25` when GitHub returns HTTP 5xx on rerun job listings. All `gh api --include` requests are serialized and bounded by `--request-budget` (default `2000`), stopping immediately on HTTP `429` or rate-limit responses while preserving `Retry-After`.
- **6-thread double-fetch race check**: `Collector._run()` fetches each shard's files in parallel with `ThreadPoolExecutor(max_workers=6)` (bounded to `MAX_FILE_BYTES = 16 MiB` and rejecting HTML proxy login pages), then immediately re-fetches the result files (excluding `plan/shards/{shard}.list`) to detect mid-collection replacement (`fetch_consistency = "changed_during_fetch"`).
- **Systemd timer**: `systemd/cubrid-tcc-sync.timer` runs `OnCalendar=hourly` with `Persistent=true`. `systemd/cubrid-tcc-sync.service` injects the install-time `PATH`, reads `%E/cubrid-tc-chronicle/sync.env`, and runs `cubrid-tcc sync-data --if-locked-skip`.

## Pure parser v4 and CI format drift handling

`parse()` in `src/chronicle/parsing.py` (`PARSER_VERSION = 4`) operates strictly in memory on a `Bundle` of raw bytes and never executes shell metadata:

- **Path normalization**: `canonical_path()` rejects backslashes, control characters, `..` traversal, and unknown absolute roots; strips `/home/<slug>/`, `<slug>/`, and `CUBRID/<slug>/` (`cubrid-testcases` for `sql`/`medium`, `cubrid-testcases-private-ex` for `shell`); and requires `<suite>/.../cases/...` ending in `.sql` or `.sh`.
- **Key-value metadata**: `properties()` parses `key=value` lines literally, stripping matching single or double quotes and rejecting malformed or duplicate keys.
- **Provenance and return codes**: `build.read` provides `engine_sha` (`sha`) and `build_mode` (`mode`); `tc.read` provides `testcase_sha` (`tc_sha`) and `tc_branch`; `plan/split.meta` cross-checks `tc_sha`; `shard.done` validates `suite`, `idx`, `assigned`, and exit codes (`test_rc` written after `2026-10-18`, `ctp_rc` before). Unstable double-fetch (`changed_during_fetch`) records `provenance_conflict` and nulls `engine_sha` and `testcase_sha`.
- **SQL and medium (`summary_info`)**: Matches leaf lines against `^(.+):([^\s:]+)\s+([0-9]+)ms$` (`ok` becomes `PASS`, `nok` becomes `FAIL`) and reconciles counts against the suite-root line `<suite>/:total passed failed`.
- **Shell (JUnit XML + `test_status.data` + `plan/shard.list`)**: Rejects `<!DOCTYPE` and `<!ENTITY` before `ElementTree.fromstring()`. Handles the November 2026 filename rename between `test-results/linux_shell_64bit_optdebug.xml` (where `testsuite/@tests` counts all cases including skipped) and legacy `test-results/test-shell.xml` (where `testsuite/@tests` counted executed cases only). Reconciles `test_status.data` counters and checks `plan/shard.list` against observed JUnit cases without inventing `NOT_RUN` outcomes for missing verdicts.
- **Workflow and suite drift**: `shard_job()` accepts both `shard <suite> <NN>` and `<suite> / shard <suite> <NN>` (introduced `2026-11-17`). `test_sql_by_cci` (`sql_by_cci`) is listed in `UNSUPPORTED_SUITES` and returns `UNSUPPORTED_SUITE` (`suite_not_collected`) with exit `0` on queries or exit `2` (`unsupported_suite`) on `sync-data`.

## Storage and schema design

### Content-addressed gzip archive

`Archive` (`src/chronicle/storage.py`) stores every raw artifact, JSON run payload, discovery response, and execution manifest under `objects/<sha[:2]>/<sha>.gz` using `gzip.compress(data, mtime=0)`. Writes use `tempfile.mkstemp` in the prefix directory, flush and `os.fsync`, atomically swap with `os.replace`, verify the digest via `Archive.read()`, and `os.fsync` both the bucket directory and `objects/`. New data directories are created with mode `0700`, and `history.sqlite3` and `writer.lock` use mode `0600`.

### SQLite WAL Layout v5

`SCHEMA_VERSION` remains `1` while additive query tables and indexes track `LAYOUT_VERSION = 5` in `meta`:

- **Core tables (7)**: `meta`, `run`, `execution`, `testcase`, `observation`, `discovery`, `availability`.
- **Derived layout tables (5)**: `run_summary`, `run_shard`, `discovery_run`, `discovery_indexed`, `run_queue`.
- **Explicit indexes (8)**: `observation_history`, `execution_time`, `execution_run`, `execution_sha`, partial `observation_failures` (`WHERE outcome IN ('FAIL','ERROR')`), `run_revisit` (`ON run(repository, revisit_at)`), `run_shard_run`, and `discovery_run_discovery`.

Read-only queries open `history.sqlite3` with `?mode=ro` URI mode and `BEGIN`, holding a consistent WAL snapshot. If an older index lacks the layout tables or has a stale `metadata_digest`, `_runs()` and `_selected_runs()` fall back to parsing the JSON in memory without writing. During `reparse()`, `Index.reparse()` opens `BEGIN IMMEDIATE`, re-verifies and re-parses every active bundle using nested `SAVEPOINT ingest` inside `Index.ingest()`, and updates `active` flags and `meta.generation` in one atomic commit.

## Offline query engine and epistemic guarantees

- **Orthogonal axes**: `status()` reports `status` (`FAILING`, `PASSING`, `MIXED`, `UNKNOWN`, `NOT_INDEXED`), `flakiness.assessment` (`SUSPECTED`, `NOT_OBSERVED`, `UNKNOWN`), and `freshness.state` (`FRESH`, `STALE`, `UNKNOWN`) separately.
- **Flakiness requirements**: `flakiness.assessment == "SUSPECTED"` requires an independent `PASS` and `FAIL`/`ERROR` pair with identical values across all seven fields: `engine_sha`, `testcase_sha`, `build_mode`, `ctp_sha`, `platform`, `configuration_digest`, and `execution_variant`. Within one run, `_independent()` requires verified non-null `attempt`, `job_id`, and `shard` values where at least one differs.
- **Refreshability and `suggested_sync`**: `REFRESHABLE_REASONS` (`discovery_incomplete`, `discovery_stale`, `discovery_freshness_unknown`, `not_indexed`, `metadata_stale`, `run_metadata_unknown`, `runs_in_progress`, `source_unreachable`) set `needs_refresh = true` and populate `suggested_sync` as an argv list (`<= 5` `--run` flags, `--missing` queue drain, or `--since`/`--until`). Structural gaps (such as `attempt_unresolved`, `provenance_unresolved`, `count_mismatch`, `observation_stale`) never set `needs_refresh`.
- **History and git ancestry**: `history()` classifies targets as `SEEN_BEFORE`, `FIRST_OBSERVED_IN_WINDOW`, or `UNKNOWN_HISTORY`. When `--ancestor-of` and `--engine-repository` are supplied, `_ancestor()` runs `git -C <repo> merge-base --is-ancestor <sha> <target>` offline and groups prior failures into `ancestors`, `same_branch`, or `other_or_unknown_branch`.
- **Partial index plan steering**: When querying across runs without `--run` or `--pr`, `Queries.failures()` forces `FROM observation o INDEXED BY observation_failures` so SQLite scans only failed observations rather than scanning tens of thousands of `execution` rows.
- **Absence and attempt limits**: Missing verdicts never become `PASS`. When every snapshot in a window comes from failure-only lists, `absence()` sets `not_indexed_reason = "suite_failures_only"`. Because `TCC_STORE_URL` reuses run directories across retries, multi-attempt runs preserve verdicts with unresolved attempt attribution.

## Read-only web UI and measured corpus scale

`web.py` wraps the same `Queries` class in a read-only `ThreadingHTTPServer` (`_DualStackServer` with `IPV6_V6ONLY = 0` when dual-stack IPv6 is available). By default (`local=False`), `interface_addresses()` in `network.py` calls `ip -j address show up` (`iproute2`) to enumerate active non-link-local IPv4/IPv6 addresses for `Host` validation. Requests pass `Host` and `Origin` checks, exchange a 32-byte `secrets.token_urlsafe(32)` URL token via `303` redirect into an `HttpOnly; SameSite=Strict` `chronicle-<port>` cookie, and receive `Cache-Control: no-store` plus strict CSP (`default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'`).

| Endpoint | Behavior and HTTP codes |
|---|---|
| `GET /`, `/app.css`, `/app.js` | Static SPA assets from `src/chronicle/static/` (`200`) |
| `GET /api/overview` | Indexed run, snapshot, testcase, and coverage counts (`200`) |
| `GET /api/cases` | Paged testcase catalog (`q`, `suite`, `failed_only`, `limit` 1..100, `offset`) (`200`, `400`) |
| `GET /api/coverage` | Discovery and shard/result gap report (`200`, `400`) |
| `GET /api/history` | Full testcase history with `coverage="full"` (`200`, `400`, `409` on `AmbiguousIdentity`) |
| `GET /api/evidence` | Manifest listing or SHA-256-verified raw bytes for `?execution=ID&file=NAME` (`200`, `400`, `404`) |

Unauthenticated requests return `401`, disallowed `Host`/`Origin` headers return `403`, and missing or unreadable SQLite indexes return `503`.

Measured scale from the repository reports:

- **Pilot corpus ([docs/pilot.md](./docs/pilot.md))**: 4 runs, 72 snapshots, 39,422 explicit outcomes; synthetic 10,000,000-observation SQLite benchmark (1,046,851,584 bytes) completed five single-testcase history queries in 69.584 to 77.889 ms.
- **Expanded validation corpus ([docs/history-expansion.md](./docs/history-expansion.md))**: 368 indexed runs (370 discovered), 7,327 snapshots, 2,518,123 outcomes across 21,993 testcase identities (`history.sqlite3` 767,655,936 bytes; 27,205 gzip objects totaling 52,092,359 logical bytes), with 12.531 ms median failure-only catalog latency and 803.328 ms median `cbrd_27461` history latency.
