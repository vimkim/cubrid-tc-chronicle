# Chronicle CLI guide

Version: **0.3.0**. Supported host: Linux with Python 3.12 or later.

The [web UI](web.md) uses these same queries. Start it with `just serve` or `uv run cubrid-tcc serve` to listen on all interfaces and print the available LAN, VPN, and loopback URLs. Use `just serve-local` or `uv run cubrid-tcc serve --local` for loopback-only access.

## Help and examples

```sh
cubrid-tcc
cubrid-tcc --help
cubrid-tcc status --help
cubrid-tcc sync-data --help
```

A bare `cubrid-tcc` prints help and examples, then exits with code 0.
Help requires no local index, authentication, or network access.
Every command's `--help` includes examples, option descriptions, and relevant defaults.
Argument errors return code 2 and point to help for examples.

For agents, start with `cubrid-tcc status NAME --json`.
Use `cubrid-tcc find NAME --json` to resolve ambiguous names.
Read the report's freshness and coverage before interpreting its verdict.
Use `sync-data` to collect missing or stale evidence.
Put global `--data-dir` and `--repository` options before the command.
The `--json` option works before or after the command.

## Install and update

Run `just install` (alias for `just sync`) from the primary checkout on `main`. It reinstalls
`cubrid-tcc` with `uv tool install --reinstall .`, checks the installed version, and runs
`just install-skills` to install the bundled `cubrid-tcc` agent skill.
The command then works from any directory. `just setup` installs the locked development environment.

The executable is named `cubrid-tcc` (CUBRID Testcases Chronicle). Reinstalling removes the
former project-installed `tcc` executable. Update scripts and agent instructions from `tcc`
to `cubrid-tcc`, and from `just tcc` to `just cubrid-tcc`. No executable alias is installed.
The data directory and the `TCC_DATA_DIR` and `TCC_STORE_URL` settings are unchanged.

`daily-update` registers tool repositories explicitly. The companion dotfiles change adds
`~/gh/cubrid-tc-chronicle`. Daily upkeep requires a clean primary `main` tracking the expected
`origin/main`. It fetches remote `main`, fast-forwards, and runs `just sync`.
It skips dirty or unsuitable checkouts. It never invokes Chronicle data collection.

Use `just sync-data` or `cubrid-tcc sync-data` to collect evidence. The legacy `sync` subcommand
remains available as `cubrid-tcc sync` and prints a migration notice to stderr.
`just sync` accepts no collection arguments.

## Testcase status for agents

```sh
cubrid-tcc status cbrd_27461 --json
cubrid-tcc status cbrd_27461.sql --suite sql --variant unknown --json
cubrid-tcc status cbrd_27461 --pr 7925 --days 7 --json
cubrid-tcc status cbrd_27461 --branch develop --engine b74043df --json
cubrid-tcc status cbrd_27461 --since 2026-10-15 --until 2026-10-16 --limit 3 --json
```

The query reads the local index without network access or a browser. It defaults to a 14-day
window ending now. `--days N` selects a different length. `--since` replaces that length.
`--until` sets the window end. Date bounds select complete UTC days.
Windows use run creation time. Latest verdicts use recorded execution completion time.

Names resolve as they do for `history`. Supply a full path, suite, or variant when several identities
match. Use `--variant unknown` for missing variants. Identities never combine automatically.
Branch, engine, and PR filters require retained evidence. An unknown reference cannot match a filter.
Excluded observations with unknown filter fields keep the status unknown because they can hide a newer verdict.

Read these independent report fields:

| Field | Meaning |
|---|---|
| `status` | Latest observed verdict classification within the window and scope |
| `counts`, `runs`, `failure_runs`, `passing_runs` | Explicit outcomes and distinct run counts, without estimating a failure probability |
| `latest_known`, `latest_known_count` | Observations at the latest known completion time, with the total before the example limit |
| `latest_known_failure`, `latest_known_pass` | Most recent ordered evidence of each kind, or `null` |
| `flakiness` | Comparison of independent executions with equal recorded context |
| `freshness` | Discovery age and TC observation age, checked separately |
| `coverage`, `reasons` | Discovery, result, provenance, ordering, and filter limitations |
| `recent` | Bounded evidence references, newest known completion first, then unordered records |

Status classifications are:

| Value | Rule |
|---|---|
| `FAILING` | Latest known completion contains FAIL or ERROR, without PASS |
| `PASSING` | Latest known completion contains PASS, without FAIL or ERROR |
| `MIXED` | Latest known completion contains both PASS and FAIL/ERROR |
| `UNKNOWN` | No observations in the window, unknown ordering, uncertain filters, or only SKIP/NOT_RUN at the latest completion |
| `NOT_INDEXED` | No retained testcase identity matches |

Any unordered observation prevents a latest-status claim. `latest_known` still exposes ordered evidence.
A later pass never deletes a previous failure. Status describes observations in the selected scope.
It does not establish that a testcase passes on the current engine head.

`flakiness.assessment` is `SUSPECTED` only when independent PASS and FAIL/ERROR evidence share all these fields:

- Engine SHA and testcase SHA.
- Build mode and execution variant.
- CTP SHA, platform, and configuration digest.

Different runs count as independent. Within one run, both executions need verified attempt and job
identities, with a distinct attempt, job, or shard. Repeated records with unresolved invocations
cannot establish independence. Multiple snapshots of one mutable result directory are insufficient.
Missing comparison fields remain unknown. Different revisions can explain mixed outcomes without flakiness.

`NOT_OBSERVED` means at least one comparable context has independent repeat evidence without a mixed pair.
It does not prove stability. `UNKNOWN` means comparable repeat evidence is insufficient.
`mixed_outcomes` records the broader PASS and FAIL/ERROR mixture even when context prevents classification.
Examples include the full context and both retained evidence references. Real collected history often
lacks some context fields, so mixed outcomes can still yield `UNKNOWN`.

`freshness.state` combines discovery age and TC observation age. Each becomes `STALE` after 24 hours
by default. Change this threshold with `--max-age-hours`. Missing timestamps yield `UNKNOWN` unless
another age is already stale. `last_sync` is informational: a recent sync stamp does not prove fresh discovery.
Discovery age uses both the window end and its check time. A future window end cannot keep an old scan fresh.
`needs_refresh` is true only when a sync can clear a reason, scoped to the query window and suite. Reasons that a sync never clears are structural and do not set it: unresolved attempts, denied or missing result files, parser diagnostics, `provenance_unresolved`, `count_mismatch`, `runner_error`, `ordering_unknown`, `observation_stale`, and so on.
`freshness.refreshable_reasons` lists the reasons that set the flag; `freshness.structural_reasons` lists the rest (the whole `reasons` list is unchanged).
Refreshable codes: `not_indexed`, `metadata_stale`, `run_metadata_unknown`, `runs_in_progress`, `source_unreachable`, `discovery_stale`, `discovery_freshness_unknown`, and `discovery_incomplete`.
A discovery gap at the end of the window that is younger than `--max-age-hours` is tolerated: it moves to `structural_reasons`, because fresh discovery lags a live window end by design.
`freshness.suggested_sync` is `null` unless `needs_refresh` is true. Otherwise it is an argv list for cubrid-tcc (run it without a shell). With 5 or fewer runs to refresh and no discovery gap, it names them: `["cubrid-tcc","sync-data","--run","7","--run","8","--suite","shell","--revisit-limit","0"]`. When every refreshable run is a discovered-but-unimported run, it is `["cubrid-tcc","sync-data","--missing","--since",D,"--until",D,("--suite",S)]`. In any other case it names the exact uncovered window with `--since` and `--until` and `--revisit-limit 0`. It carries `--suite` when the query has a suite. `coverage` carries the same `needs_refresh`, `refreshable_reasons`, `structural_reasons` and `suggested_sync` fields for the coverage scope.

`--limit` bounds each evidence list and the failed-commit list, from 1 to 100, with a default of 5.
Counts and classifications always use every scoped observation. `failed_engine_commit_count` retains
the full count. Truncation flags identify shortened lists. Status coverage replaces gap lists with counts.
Use `cubrid-tcc coverage --json` with the same suite and window to inspect the full gaps.
Evidence references include local execution IDs, source URLs, digests, locators, and retained PR details.

For an agent workflow:

1. Run `cubrid-tcc status NAME --json`.
2. Resolve exit code 3 with a returned path, suite, or variant.
3. Inspect `status`, `flakiness.assessment`, `freshness`, and coverage separately.
4. If freshness or coverage is insufficient, collect a chosen window with `cubrid-tcc sync-data`, then repeat the query.
5. Use `cubrid-tcc history NAME --json` or `cubrid-tcc explain --run ID --case NAME --json` to investigate recurrence.
6. Read retained bytes with `cubrid-tcc evidence --execution ID --file FILE` from an evidence reference.

Query exit code 0 includes FAILING, UNKNOWN, and NOT_INDEXED. It means the query succeeded.
With `--json`, every outcome writes exactly one JSON document to stdout and nothing to stderr, including errors. Without `--json`, errors and the ambiguity list are human text on stderr. Exit codes stay 0, 2, and 3.

| Outcome | Exit | Document |
|---|---|---|
| Report | 0 | the command's report |
| Invalid arguments | 2 | `{"schema_version":1,"error":"usage_error","message":…}` |
| Operational or collection error | 2 | `{"schema_version":1,"error":"operational_error","message":…}` |
| Uncollected suite in `sync-data` | 2 | `{"schema_version":1,"error":"unsupported_suite","message":…}` |
| Ambiguous identity or occurrence | 3 | `{"schema_version":1,"error":"ambiguous_identity","message":…,"candidate_count":N,"candidates":[…]}` |

`candidates` holds at most `--limit` entries (default 20) on `status`, `history`, and `explain`. `candidate_count` is the full number. Narrow the name or select a suite to reduce it.

### Suites

Every `--suite` accepts `sql`, `medium`, `shell`, and the CI job names `test_sql`, `test_medium`, `test_shell` as aliases. `sql_by_cci` and `test_sql_by_cci` are known but not collected. Query commands answer them with exit 0, `status` (or `history_result`) `"UNSUPPORTED_SUITE"`, and `reasons: ["suite_not_collected"]`. `sync-data` exits 2 with an `unsupported_suite` error. Any other value is a usage error.

### Why nothing came back

`status` and `history` carry `not_indexed_reason`, `suite_last_sync`, and `suite_last_checked`. `suite_last_sync` is the newest recorded job completion time of an indexed execution in the suite, or in all suites when none is selected. `suite_last_checked` is the latest time a sync saw any of those snapshots. A revisit of an old run advances `suite_last_checked` only, so a `suite_last_sync` far behind it shows that recent runs are not being imported. `not_indexed_reason` is `null` when the testcase has observations in scope. Otherwise:

| Code | Meaning |
|---|---|
| `suite_failures_only` | In the window, every snapshot of the suite lists failures only, so passes are not recorded. Absence means only "did not fail" |
| `never_observed` | No indexed run of the suite contains this path |
| `observed_outside_window` | The path is indexed, but has no observation in the query window (`status` without branch, engine, PR, or variant filters; `history` with `--since` or `--until`) |

`suite_failures_only` takes precedence, because it describes the evidence rather than the path.

## Collection

Run commands from the project checkout after `uv sync --locked`. GitHub reads use the existing `gh` authentication. Configure the internal result store URL via `TCC_STORE_URL`, `~/.config/cubrid-tc-chronicle/sync.env`, or `sync-data --store URL`.

```sh
uv run cubrid-tcc sync-data --run 38868725373
uv run cubrid-tcc sync-data --run 38848190241 --suite sql
uv run cubrid-tcc sync-data --since 2026-10-15 --until 2026-10-16 --suite sql --json
```

Date-only bounds include each complete UTC day. Timestamp bounds include both endpoints, at one-second precision. Discovery uses **run creation time**. Query date filters use the same basis. Testcase execution order uses recorded job completion time when the evidence supports that ordering.

Without a run or window, `sync-data` discovers the preceding 24 hours. `--since` without `--until` means until now. Every synchronization also checks up to 20 due runs from the persistent revisit queue; with `--run` or `--missing`, `--revisit-limit` defaults to 0 (an explicit value still applies).

`sync-data --missing [--since D --until D] [--suite S]` imports runs that a complete discovery listed but no sync imported (for example after the request budget ran out). They wait in the `run_queue` table (layout 3), and `--missing` drains them oldest first under `--request-budget` with no new discovery. Each run commits on its own, so an interrupted drain keeps its progress. The dates only filter the queue. The JSON result reports `missing_remaining`. A run that fails for a reason other than the budget moves behind the rest. Use `--revisit-limit 0` to collect only the explicit selection. New runs receive a second check after 15 minutes. Completed runs then remain due for checks every 12 hours. In-progress runs remain due every 15 minutes. These are queue deadlines. A manual `sync-data` performs the checks. Chronicle does not install a scheduler.

Chronicle serializes GitHub requests. Discovery follows pages and splits windows before the filtered 1,000-run cap. Changed counts or duplicate page entries prevent complete discovery coverage. `--request-budget 2000` bounds GitHub requests. Rate-limit responses stop collection and preserve any `Retry-After` value in the error. Retry a failed synchronization to resume retained progress.

Collection also retains the associated PR's number, title, author, and links. Refresh these details for existing history without downloading testcase results:

```sh
just sync-data --pr-metadata-only
just sync-data --pr-metadata-only --run 38868725373
```

Without `--run`, this mode processes all retained run records for the selected repository. It accepts no date or suite filters. It preserves snapshot IDs, observations, and revisit deadlines. It uses the same request budget, with one PR lookup per distinct PR in the batch. Lookup failures return exit code 2. Successful updates remain retained for a retry.

For comment-triggered and dispatched CUBRID runs, Chronicle reads the `PR #NUMBER · ` prefix from the recorded run title. PR events can supply one explicit association through `pull_requests`. Other runs retain an unknown PR. Testcase branches, CI actors, and current PR heads do not establish this association.

Chronicle reads the author from the [GitHub pull request response](https://docs.github.com/en/rest/pulls/pulls#get-a-pull-request). It archives that response and records its checksum and retrieval time. A missing author remains unknown. A failed refresh preserves previously retained author details and reports the lookup error. PR titles and account names describe the latest successful lookup.

Each run import enumerates every workflow attempt and its jobs. Internal result reads use at most six threads. A second read detects files that change during collection. Such snapshots retain their verdicts but lose verified revision attribution. A stable fetch cannot establish an attempt number.

Chronicle collects small provenance, plan, and verdict files. Each HTTP response has a 16 MiB limit. An unavailable store or rejected response remains a coverage gap. A `404` means `access_denied_or_missing`, without an expiration claim. SQL failure details in supplementary XML and large core/debug archives remain outside this release.

## Offline queries

```sh
uv run cubrid-tcc find cbrd_27461
uv run cubrid-tcc history sql/_36_guava/cbrd_27461/cases/cbrd_27461.sql --commits
uv run cubrid-tcc explain --run 38868725373 --suite sql \
  --case sql/_36_guava/cbrd_27461/cases/cbrd_27461.sql --json
```

`find` lists candidate identities. `history` accepts a full path, basename, suffix, or ticket fragment. Ambiguous identities require a full path, suite, or variant. Case spelling remains significant for identity. Fragment search ignores case.

`history` anchors its summary to the latest ordered indexed failure. `explain` selects a failure in a particular run. If several failure snapshots match that run, select `--execution ID` instead. `--ordinal N` resolves repeated case records inside a snapshot. A passing retry remains a separate observation and does not remove an earlier failure. A plan without case-level execution evidence cannot establish `NOT_RUN`.

History filters include `--suite`, `--since`, `--until`, `--engine SHA_PREFIX`, `--branch`, `--pr`, `--outcome`, and `--variant`. Use `--variant unknown` for records without a known variant. The `--pr` filter uses the retained run association or explicit execution PR metadata. Branch matching requires recorded engine references. A workflow branch or testcase branch cannot substitute for an unknown historical engine reference.

The target summary, occurrence list, and `--commits` output include the PR number, title, author, base branch, and head branch. JSON occurrences expose a `pull_request` object, or `null` when the association is unknown. The object includes `number`, `url`, `title`, `base_ref`, `head_ref`, `author`, `author_url`, and `association`. Enriched objects also include `metadata_digest` and `checked_at`. An `error` field records a failed refresh. Queries remain offline. An observed failure in a PR's CI run does not identify the change that caused it.

`base_ref` names the PR's destination branch. `head_ref` names its source branch. Both reflect the last successful metadata refresh. They do not establish historical engine references or affect `--branch` filtering. Refresh existing history with `just sync-data --pr-metadata-only` to collect these fields. Unavailable titles and branch names remain explicit.

`find`, `history`, and `explain` return compact coverage by default, as `status` does: the gap lists (`missing_runs`, `stale_runs`, `unverified_runs`, `missing_shards`, `gaps`, `in_progress_runs`) become `coverage.gap_counts`. Those lists are suite-wide, not about one testcase, and filled about 63 % of a per-testcase answer. Pass `--coverage full` for the lists, or use `coverage --json`. `prior_failures` holds execution IDs. Each ID is also an `id` in `occurrences`, which carries the full record. These two reports use `schema_version: 2`.

An optional ancestry filter uses a local engine Git checkout:

```sh
uv run cubrid-tcc history sql/_36_guava/cbrd_27461/cases/cbrd_27461.sql \
  --ancestor-of b74043dfabe0ad36ee4939353a8848a939f90184 \
  --engine-repository /path/to/CUBRID --json
```

Missing commits or an unavailable Git checkout produce unknown ancestry. Queries do not fetch Git objects. Earlier failures include comparison fields for testcase revision, tooling, build mode, platform, configuration, and variant. Missing fields remain unknown. Mixed pass/fail outcomes establish a possible intermittent failure only when every recorded context field agrees.

## Classification and coverage

`explain --run R` (and `history --run R`) adds `target_run_indexed`: `false` when run R has no run metadata or snapshot in the index, else `true`. It is `null` when the query names no run. When it is `false`, the report's `suggested_sync` is the run sync `["cubrid-tcc","sync-data","--run","R","--suite","S","--revisit-limit","0"]`; otherwise `suggested_sync` is `null`. A `false` value means the run is not indexed; with `true`, an empty `target` means the testcase did not fail in that run.

| Result | Meaning |
|---|---|
| `SEEN_BEFORE` | An earlier case-level failure exists in the selected scope |
| `FIRST_OBSERVED_IN_WINDOW` | No earlier failure matches, and the selected discovery and result window is complete |
| `UNKNOWN_HISTORY` | Missing evidence or uncertain order prevents the stronger conclusion |

The current shared result directories do not encode testcase execution attempts. The collector therefore leaves attempt and job attribution unresolved. A unique completed job in a run with one attempt can supply ordering. It does not supply a verified attempt identity. Live results usually retain `UNKNOWN_HISTORY` when no earlier failure is found. Replay tests exercise all three classifications with explicit provenance.

The timeline counts **retained result snapshots**. A mutable shard can produce several snapshots, and unresolved invocation identity can prevent an exact execution count. Distinct failed commit counts exclude observations without a verified engine SHA.

```sh
uv run cubrid-tcc coverage --since 2026-10-16T07:39:00Z \
  --until 2026-10-16T07:47:00Z --suite sql --json
```

Coverage reports discovery, missing runs and shards, individual result gaps, unresolved revisions and attempts, earliest retained execution, and synchronization time. Default coverage spans the retained run metadata and discovery windows. A narrow discovery interval does not silently cover manually imported runs outside it. A complete window still cannot detect every upstream run removed before initial indexing.

## Storage and replay

The default data directory is `$XDG_DATA_HOME/cubrid-tc-chronicle`, or `~/.local/share/cubrid-tc-chronicle` when that variable is absent. Set `TCC_DATA_DIR` or use the global `--data-dir` option to select another index. Set `TCC_STORE_URL` or `sync-data --store URL` to change the result store. Global `--repository OWNER/REPO` selects the GitHub repository.

```sh
uv run cubrid-tcc --data-dir /path/to/private-index sync-data --run 38868725373
uv run cubrid-tcc evidence --execution 1 --json
uv run cubrid-tcc evidence --execution 1 --file summary_info
uv run cubrid-tcc reparse --json
uv run cubrid-tcc inspect tests/fixtures/sql-recorded/bundle.json
```

Snapshot IDs come from query output and belong to one local index. `evidence` checks retained object hashes before printing raw bytes. JSON history includes the original URL, evidence digest, locator, parser version, and manifest digest. The original URL can change after a rerun. The retained object preserves the bytes used by the parser.

New data directories use mode `0700`. New database, archive, and writer-lock files use mode `0600`. Existing directory permissions remain unchanged. Keep private shell evidence in this restricted directory.

The database uses SQLite WAL. One process holds the writer lock. Queries use read-only connections and a consistent transaction snapshot. Imports publish an execution atomically after archive verification. Interrupted imports can leave unreferenced compressed objects, but cannot publish half an execution. `reparse` verifies every active bundle before it atomically selects the new parse generation. Older evidence remains retained.

### Query columns and migration

Queries read run and discovery facts from columns, not from the GitHub JSON: `run_summary` (created and updated time, status, attempt, PR association), `run_shard` (the `shard SUITE N` jobs of each run, also named `SUITE / shard SUITE N` since 2026-11-17), `discovery_run` (the runs each complete discovery listed), `discovery_indexed` (which discoveries are filled), and `run_queue` (missing runs pending backfill). The `layout` row in `meta` records version 5; upgrading through layout 5 rebuilds `run_summary` and `run_shard` from the retained run JSON and adds the `run_revisit` index that retires completed runs older than 48 hours to `REVISIT_SETTLED`. `schema_version` stays 1, so Chronicle builds without these columns still open the index and keep working.

An index from an older build moves to this layout with one writing step that runs once:

```sh
cubrid-tcc migrate --json     # {"migrated": true, "runs": N, "discoveries": M}
```

`sync-data`, `reparse`, and `migrate` all run this step when they open the index, under the writer lock. It commits as one transaction, so concurrent readers keep their snapshot and never see a partial backfill. A second run changes nothing and reports `"migrated": false`. A second writer gets the usual "another Chronicle writer is active" error.

Queries never write. On an index that is not migrated, they still return the same answers by parsing the run JSON as before (about 10 s and 1 GB). They also parse only the runs and discoveries whose columns are missing or stale. A run is stale when its `metadata_digest` differs from the one recorded in `run_summary`, as happens after an older build replaces the run. Run `cubrid-tcc migrate` once after upgrading to remove that cost. Builds without this layout do not update the columns, so run `migrate` again after one of them writes.

JSON reports use `schema_version: 1`, except `find`, `history`, and `explain` (version 2: compact coverage by default, `prior_failures` as IDs). Command exit codes are:

| Code | Meaning |
|---|---|
| `0` | Successful query or collection, including empty matches and explicitly partial result coverage |
| `2` | Operational error, invalid arguments, incomplete discovery, or failed GitHub run collection |
| `3` | Ambiguous testcase identity or target occurrence |

Inspect `coverage` after collection. An exit code of zero does not establish complete historical coverage.
