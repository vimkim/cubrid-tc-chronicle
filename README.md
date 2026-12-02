<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/hero-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/hero-light.svg">
    <img src="./assets/readme/hero-light.svg" width="100%" alt="cubrid-tc-chronicle offline CI failure index and web UI pipeline">
  </picture>
</p>

<p align="center"><strong>English</strong> · <a href="./README.ko.md">한국어</a></p>

`cubrid-tc-chronicle` (`cubrid-tcc`) indexes CUBRID GitHub Actions (`gha-ci`) testcase results and PR metadata into a local SQLite WAL database and SHA-256 gzip archive. Team members, AI agents, and downstream tools query testcase status, suspected flakiness, and failure history offline from the CLI or a read-only local web UI.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/how-it-works-light.svg">
    <img src="./assets/readme/how-it-works-light.svg" width="100%" alt="cubrid-tc-chronicle system architecture from upstream gha-ci and TCC_STORE_URL to offline CLI and web UI">
  </picture>
</p>

The collector reads `gha-ci` workflow runs through `gh` and downloads shard artifacts from the internal result store (`TCC_STORE_URL`). Pure parser v4 extracts explicit verdicts and provenance without executing shell code, stores raw blobs in content-addressed gzip objects, and commits observations atomically into SQLite WAL Layout v5. Read-only queries (`status`, `history`, `failures`, `serve`) read that local index offline without contacting GitHub or the store.

| Tool | Role | Upstream inputs | Consumers |
|---|---|---|---|
| `cubrid-ci` | Exact-commit deep evidence collector and offline verifier | GitHub Actions (`gha-ci`) and internal CI store | Developers, CI audit workflows, `cubrid-tcr` (`check --ci-attempt`) |
| `cubrid-tc-chronicle` (`cubrid-tcc`) | Multi-run historical failure indexer and read-only web UI | Independently reads GitHub Actions (`gha-ci`) and `TCC_STORE_URL`; does not ingest `cubrid-ci` bundles | Engineers, AI agents, `cubrid-tcr` (subprocess JSON) |
| `cubrid-tc-registry` (`cubrid-tcr`) | Curated testcase knowledge, known-issue rules, and blocker verdicts | Consumes both `cubrid-tcc` JSON and `cubrid-ci` suite attempt bundles | Engineers, PR triage, release/unblock checks |

See [ARCHITECTURE.md](./ARCHITECTURE.md) for the module map, ingestion mechanics, SQLite schema, and epistemic rules.

## Quickstart

Requirements: Linux, Python 3.12+, [`uv`](https://docs.astral.sh/uv/), [`just`](https://github.com/casey/just), an authenticated `gh` CLI, and access to `TCC_STORE_URL` during collection.

```sh
just setup
just install   # run from the primary main checkout to install cubrid-tcc and agent skills
cubrid-tcc sync-data --run 38868725373 --suite sql --revisit-limit 0
cubrid-tcc status cbrd_27461 --suite sql --json
```

To collect recent `gha-ci` runs every hour in the background, install and start the `systemd --user` timer after `cubrid-tcc` and `gh` are on `PATH` and `TCC_STORE_URL` is configured:

```sh
just install-timer
systemctl --user enable --now cubrid-tcc-sync.timer
just timer-status
just timer-logs
```

## Proof

![CUBRID TC Chronicle read-only local web UI showing cbrd_27461.sql recurrence history](./docs/assets/web-ui.png)

Inspecting a checked-in shard bundle runs offline without touching the SQLite index (`cubrid-tcc inspect tests/fixtures/medium-failure-recorded/bundle.json`):

```json
{
  "schema_version": 1,
  "observations": [
    {
      "path": "medium/_08_mc_ind/cases/I004_bulkinsco.sql",
      "outcome": "PASS",
      "raw_verdict": "ok",
      "evidence": "summary_info",
      "locator": "25",
      "duration_ms": 48.0,
      "ordinal": 1
    }
  ],
  "diagnostics": [],
  "engine_sha": "b755678cd9a3ab465215228d5664f7f1edf24846",
  "testcase_sha": "bdba62aee0faec05abdd861518824c69b6c1b3c5",
  "testcase_branch": "tc/pr-7925",
  "build_mode": "debug",
  "complete": true,
  "parser_version": 4
}
```

In the 368-run validation corpus documented in [docs/history-expansion.md](./docs/history-expansion.md) (7,327 snapshots, 2,518,123 outcomes), the partial failure index keeps failure-only catalog queries at 12.531 ms median (13.974 ms maximum) and single-case history queries at 803.328 ms median.

## Usage and configuration

Put global options (`--data-dir`, `--repository`) before the subcommand; `--json` works in either position. With `--json`, every outcome writes one JSON document to `stdout` while progress goes to `stderr`.

### Subcommands

| Command | Purpose | Key flags |
|---|---|---|
| `sync-data` | Collect runs from GitHub and `TCC_STORE_URL` (default past 24h) | `--run`, `--since`/`--until`, `--missing`, `--pr-metadata-only`, `--suite`, `--store`, `--request-budget`, `--revisit-limit`, `--force`, `--if-locked-skip`, `--only-host` |
| `status <CASE>` | Summarize verdict, flakiness, freshness, and compact coverage (14d default) | `--suite`, `--variant`, `--branch`, `--engine`, `--pr`, `--days`, `--since`/`--until`, `--max-age-hours`, `--limit` |
| `failures` | List `FAIL`/`ERROR` observations across runs, PRs, or days via partial index | `--pr`, `--run`, `--case`, `--suite`, `--days`, `--since`/`--until`, `--latest-run`, `--limit` |
| `find <TERM>` | Search retained paths by ticket, filename, or fragment without merging variants | `--suite`, `--variant`, `--coverage` |
| `history <CASE>` | Query all retained observations and prior failures across the full window | `--commits`, `--runs`, `--suite`, `--outcome`, `--ancestor-of`, `--engine-repository`, `--coverage` |
| `explain` | Compare one selected failure (`--run` or `--execution`) with prior failures | `--case`, `--run`, `--execution`, `--ordinal`, `--suite`, `--ancestor-of`, `--engine-repository` |
| `coverage` | Report discovery gaps, missing runs/shards, unavailable files, and provenance | `--since`, `--until`, `--suite` |
| `evidence` | List retained manifest files or verify and print raw bytes for an execution | `--execution`, `--file` |
| `reparse` | Verify retained object hashes and rebuild active observations with parser v4 | `--json` |
| `migrate` | Backfill Layout v5 query tables (`run_summary`, `run_shard`, `run_queue`, `run_revisit`) | `--json` |
| `inspect <bundle.json>` | Parse a local replay manifest offline without initializing or writing an index | `--json` |
| `serve` | Start the read-only local web UI (`--local` for loopback, default port `8765`) | `--port`, `--local` |

The legacy `cubrid-tcc sync` subcommand remains an alias for `sync-data` and prints a migration note to `stderr`.

### Exit codes and suite handling

- **Exit `0`**: command succeeded, including `FAILING`, `UNKNOWN`, `NOT_INDEXED`, `UNSUPPORTED_SUITE`, or empty matches.
- **Exit `2`**: invalid arguments (`usage_error`), operational/collection failure (`operational_error`), or `unsupported_suite` on `sync-data`.
- **Exit `3`**: ambiguous testcase identity or occurrence (`ambiguous_identity` with `candidate_count` and `candidates`).
- **Suites**: `--suite` accepts `sql`, `medium`, `shell`, and CI job aliases `test_sql`, `test_medium`, `test_shell`. `test_sql_by_cci` (`sql_by_cci`) is not collected; queries exit `0` with `UNSUPPORTED_SUITE` (`reasons: ["suite_not_collected"]`), and `sync-data` exits `2`.

### Environment, `sync.env`, and web UI auth

- `TCC_DATA_DIR`: local index directory (default `${XDG_DATA_HOME:-$HOME/.local/share}/cubrid-tc-chronicle`, created `0700` with `0600` database/lock files).
- `TCC_STORE_URL`: internal result store base HTTP(S) URL without credentials or query strings.
- `TCC_SYNC_HOST`: host guard for scheduled syncs; exits `0` without network calls when the host does not match.
- `${XDG_CONFIG_HOME:-$HOME/.config}/cubrid-tc-chronicle/sync.env`: `NAME=value` config file read by `sync-data` and `cubrid-tcc-sync.service`.
- **Web UI authentication**: `cubrid-tcc serve` discovers active LAN, VPN, and loopback addresses with `iproute2` (`ip -j address show up`), binds dual-stack when available, validates `Host` and `Origin`, and prints one-time token URLs without opening a browser. Opening a printed URL exchanges the 32-byte token for an `HttpOnly`, `SameSite=Strict` session cookie via `303` redirect and applies a strict Content Security Policy.

### Evidence guarantees

- **Independent reporting**: `status`, `flakiness.assessment`, and `freshness.state` are orthogonal. A later `PASS` never deletes an earlier failure, and mixed outcomes across different commits or unknown contexts do not establish flakiness.
- **Absence is not `PASS`**: missing shell verdicts remain coverage gaps in parser v4 (`PARSER_VERSION = 4`) rather than synthesized `NOT_RUN` rows.
- **History verdicts**: `SEEN_BEFORE` (earlier case-level failure in scope), `FIRST_OBSERVED_IN_WINDOW` (no prior failure and complete discovery/result window), and `UNKNOWN_HISTORY` (missing evidence or unresolved ordering).
- **Upstream directory reuse**: `TCC_STORE_URL` reuses run directories across workflow retries, so live shard snapshots preserve verdicts while leaving execution attempt attribution unresolved when multiple attempts exist.

## Architecture and development

Read [ARCHITECTURE.md](./ARCHITECTURE.md) and [ARCHITECTURE.ko.md](./ARCHITECTURE.ko.md) for the complete system design, or inspect the topic guides: [docs/cli.md](./docs/cli.md), [docs/web.md](./docs/web.md), [docs/design.md](./docs/design.md), [docs/pilot.md](./docs/pilot.md), [docs/history-expansion.md](./docs/history-expansion.md), [docs/cubrid-evidence.md](./docs/cubrid-evidence.md), and [docs/github-evidence.md](./docs/github-evidence.md).

```sh
just check             # ruff check, ruff format --check, and unittest (154 tests)
just browser-setup     # install optional Playwright browser dependencies
just browser-check     # headless Chromium end-to-end web UI verification
just readme-diagrams   # regenerate Archify SVGs from assets/*/source/*.json
just build             # build sdist and wheel
```

`just install` (alias `just sync`) runs `uv tool install --reinstall .` and `just install-skills`, copying `skills/cubrid-tcc` into `~/.agents/skills` and symlinking it for `~/.claude/skills`, `~/.codex/skills`, and `~/.gemini/config/skills`.

License: `cubrid-tc-chronicle` (`0.3.0`, zero third-party runtime dependencies) does not yet include a `LICENSE` file or a license field in `pyproject.toml`.
