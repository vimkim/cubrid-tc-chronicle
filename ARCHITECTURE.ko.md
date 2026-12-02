<p align="center"><a href="./README.ko.md">README</a> · <a href="./ARCHITECTURE.md">English</a> · <strong>한국어</strong></p>

# cubrid-tc-chronicle 아키텍처

`cubrid-tc-chronicle`(`cubrid-tcc`, 버전 `0.3.0`)은 CUBRID GitHub Actions(`gha-ci`) 테스트케이스 판정과 출처 메타데이터를 로컬 SQLite WAL 데이터베이스와 SHA-256 gzip 아카이브에 적재하는 무의존성 Python 3.12+ CLI 및 읽기 전용 HTTP 서버입니다.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/how-it-works-light.svg">
    <img src="./assets/readme/how-it-works-light.svg" width="100%" alt="cubrid-tc-chronicle 시스템 아키텍처 다이어그램">
  </picture>
</p>

## 범위와 생태계 배치

CUBRID CI 도구 생태계는 상류 CI 증거를 수집하거나 해석하는 세 도구로 역할을 나눕니다.

| 도구 | 담당 역할 | 데이터 출처 | 출력과 소비자 |
|---|---|---|---|
| `cubrid-ci` | 단일 커밋 대상 SHA-256 인덱스 증거 번들을 수집하고 오프라인 검증(`verify`) | GitHub Actions(`gha-ci`), 사내 CI 저장소 | 엔지니어와 `cubrid-tcr`(`check --ci-attempt`)가 읽는 단일 커밋 번들 |
| `cubrid-tc-chronicle` (`cubrid-tcc`) | 다중 런 테스트케이스 판정, PR 메타데이터, 커버리지 공백을 로컬 SQLite WAL에 적재 (`cubrid-ci` 번들은 수집하지 않음) | GitHub Actions(`gh api`)와 `TCC_STORE_URL`을 독립적으로 직접 수집 | 오프라인 CLI(`--json` 스키마 v1/v2), 읽기 전용 웹 UI(`/api/*`), `cubrid-tcr`(서브프로세스 JSON) |
| `cubrid-tc-registry` (`cubrid-tcr`) | 실패 시그니처, JIRA 링크, 분석 메모, Known-Issue 규칙, 블로커/언블록 판정 관리 | `cubrid-tcc` JSON과 `cubrid-ci` 스위트 attempt 번들을 모두 소비 | 엔지니어, PR 분류, 언블록 점검 |

`cubrid-tc-chronicle`은 `pyproject.toml`에 런타임 서드파티 의존성이 0개(`dependencies = []`)입니다. `dev`(`ruff`)와 `browser`(`playwright`) 의존성 그룹은 개발과 헤드리스 브라우저 검증에만 쓰입니다.

## 모듈 및 정적 자산 구조

| 경로 | 역할 | 핵심 심볼 |
|---|---|---|
| `src/chronicle/__init__.py` | 패키지 버전 상수 | `__version__ = "0.3.0"` |
| `src/chronicle/models.py` | 공용 상수, 데이터클래스, CI 잡 이름 파서 | `PARSER_VERSION`, `SUITES`, `UNSUPPORTED_SUITES`, `SHELL_JUNIT`, `shard_job()`, `Bundle`, `ParsedExecution` |
| `src/chronicle/provenance.py` | 실행자나 브랜치 추측 없이 런 단위 PR 번호 추출 | `run_pull_request()` |
| `src/chronicle/parsing.py` | 포맷 변화와 보안 검사를 포함한 순수 샤드 스냅샷 파서 | `canonical_path()`, `properties()`, `parse()` |
| `src/chronicle/storage.py` | 내용 기반 gzip 아카이브, SQLite WAL 스키마, Layout v5 마이그레이션, 원자적 적재 | `SCHEMA_VERSION`, `LAYOUT_VERSION`, `REVISIT_SETTLED`, `Archive`, `Index` |
| `src/chronicle/collection.py` | 상한 분할 GitHub 탐색, 6스레드 결과 다운로드, 재방문 및 누락 큐 | `GitHub`, `ResultStore`, `Collector` |
| `src/chronicle/status.py` | 보수적 최신 판정과 7개 필드 기반 flakiness 평가 | `comparison_context()`, `_independent()`, `_flakiness()`, `assess()` |
| `src/chronicle/query.py` | 읽기 전용 조회 엔진, 커버리지 공백 계산, Git 조상 판별, 부분 실패 인덱스 조회 | `REFRESHABLE_REASONS`, `Queries`, `HistoryQuery`, `StatusQuery`, `FailuresQuery` |
| `src/chronicle/network.py` | `iproute2` 기반 활성 Linux 네트워크 주소 열거 | `interface_addresses()` |
| `src/chronicle/web.py` | 듀얼 스택 읽기 전용 HTTP 서버, `Host`/`Origin` 검사, 토큰-쿠키 인증, CSP | `_DualStackServer`, `create_server()`, `serve()` |
| `src/chronicle/cli.py` | 인자 파싱, `sync.env` 로드, DB 접근 전 가드, 종료 코드(`0`, `2`, `3`) | `default_data_dir()`, `_read_sync_env()`, `_host_matches()`, `parser()`, `main()` |
| `src/chronicle/static/` | `web.py`가 서빙하는 무빌드 정적 단일 페이지 웹 UI | `index.html`, `app.css`, `app.js` |
| `systemd/` | 1시간 주기 백그라운드 수집 서비스 및 타이머 템플릿 | `cubrid-tcc-sync.service`, `cubrid-tcc-sync.timer` |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/architecture/sync-and-query-flow-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/architecture/sync-and-query-flow-light.svg">
    <img src="./assets/architecture/sync-and-query-flow-light.svg" width="100%" alt="cubrid-tc-chronicle 수집 및 조회 데이터 흐름 다이어그램">
  </picture>
</p>

## 수집 및 적재 아키텍처

### DB 접근 전 가드

`sync-data`는 SQLite를 열거나 GitHub API를 호출하기 전에 두 가지 로컬 가드를 먼저 확인합니다.

1. **호스트 가드 (`--only-host` / `TCC_SYNC_HOST`)**: `src/chronicle/cli.py`의 `_host_matches()`가 지정한 호스트명과 `socket.gethostname()`(전체 이름 및 짧은 호스트명)을 비교합니다. 일치하지 않으면 네트워크 호출이나 DB 쓰기 없이 종료 코드 `0`(`host_mismatch`)으로 끝냅니다.
2. **라이터 락 (`writer.lock` / `--if-locked-skip`)**: `Index(..., writable=True)`가 `writer.lock`에 논블로킹 `fcntl.flock(..., LOCK_EX | LOCK_NB)`를 겁니다. 다른 라이터가 락을 쥐고 있으면 `WriterLockedError`가 발생하며, `--if-locked-skip` 옵션이 있으면 종료 코드 `0`(`writer_locked`)으로 건너뜁니다.

### 탐색, 큐, 빠른 스킵

- **재귀 이진 분할 탐색**: `GitHub.discover()`는 `repos/{repo}/actions/workflows/gha-ci.yml/runs`를 초 단위 닫힌 UTC 구간 `created=lo..hi`로 조회합니다. GitHub 상한인 `total_count >= 1000`에 걸리면 최소 1초 단위까지 구간을 절반씩 재귀 분할한 뒤 `run["id"]`로 중복을 제거합니다. 완전한 탐색 결과는 `discovery`와 `discovery_run`에 적재하고 아직 임포트하지 않은 런을 `run_queue`에 넣습니다.
- **누락 런 드레인 (`--missing`)**: `Collector.queued()`는 `run_queue`를 `(attempts, created_at, run_id)` 순으로 읽어 `--request-budget` 안에서 오래된 런부터 채우고, 실패한 런은 `queue_failed()`로 뒤로 미룹니다. 각 런은 독립 트랜잭션으로 커밋됩니다.
- **빠른 스킵 (`_can_skip_discovered`)**: `--force` 없는 기간 수집에서 완료된 런의 `run_summary`가 `status == "completed"`, `has_jobs == 1`, `run_attempt`, `updated_at`과 일치하고, `source_unreachable` 기록이 없으며, `run_shard`의 모든 스위트에 `active = 1`인 `execution`이 존재하면 런별 API 호출을 생략합니다.
- **재방문 스케줄링과 48시간 은퇴**: 신규 런이나 미완료 런의 `revisit_at`은 `+15분`, `REVISIT_WINDOW`(48시간) 이내 완료 런은 `+12시간`으로 잡습니다. `updated_at`(없으면 `created_at`)이 48시간 이상 지난 완료 런은 `REVISIT_SETTLED`(`9999-12-31T23:59:59Z`)로 은퇴시킵니다. 저장소 연결 실패나 수집 중 파일 변경이 감지되면 `revisit_at`을 `+1시간`으로 재설정합니다.
- **GitHub HTTP 502 폴백**: `GitHub.pages()`는 재실행 잡 목록에서 GitHub가 HTTP 5xx를 반환하면 `per_page`를 `100 -> 50 -> 25`로 낮춰 재시작합니다. 모든 `gh api --include` 요청은 직렬로 실행되고 `--request-budget`(기본 `2000`) 제한을 받으며, HTTP `429`나 rate limit 응답 시 `Retry-After`를 보존해 즉시 중단합니다.
- **6스레드 이중 패치 레이스 감지**: `Collector._run()`은 `ThreadPoolExecutor(max_workers=6)`으로 샤드 파일을 병렬 다운로드한 뒤(`MAX_FILE_BYTES = 16 MiB`, HTML 프록시 로그인 페이지 차단), `plan/shards/{shard}.list`를 제외한 결과 파일을 한 번 더 받아 수집 도중 덮어쓰기(`fetch_consistency = "changed_during_fetch"`) 여부를 확인합니다.
- **systemd 타이머**: `systemd/cubrid-tcc-sync.timer`는 `OnCalendar=hourly`, `Persistent=true`로 동작하며, `systemd/cubrid-tcc-sync.service`는 설치 시점의 `PATH`와 `%E/cubrid-tc-chronicle/sync.env`를 읽어 `cubrid-tcc sync-data --if-locked-skip`을 실행합니다.

## 순수 파서 v4 및 CI 포맷 변화 대응

`src/chronicle/parsing.py`의 `parse()`(`PARSER_VERSION = 4`)는 원시 바이트 `Bundle`을 메모리에서만 해석하며 셸 메타데이터를 실행하지 않습니다.

- **경로 정규화**: `canonical_path()`는 역슬래시, 제어 문자, `..` 경로 이탈, 알 수 없는 절대 경로를 거부하고 `/home/<slug>/`, `<slug>/`, `CUBRID/<slug>/`(`sql`/`medium`은 `cubrid-testcases`, `shell`은 `cubrid-testcases-private-ex`) 접두사만 벗겨 `<suite>/.../cases/...` 형식과 `.sql`/`.sh` 확장자를 검증합니다.
- **안전한 키-값 파싱**: `properties()`는 `key=value` 줄만 문자 그대로 읽고 양끝의 같은 따옴표(`"`, `'`)를 벗기며 중복 키나 잘못된 형식을 거부합니다.
- **출처와 종료 코드**: `build.read`에서 `engine_sha`(`sha`)와 `build_mode`(`mode`), `tc.read`에서 `testcase_sha`(`tc_sha`)와 `tc_branch`를 읽고 `plan/split.meta`와 대조합니다. `shard.done`에서는 `suite`, `idx`, `assigned`, 실행 코드(`2026-10-18` 이후 `test_rc`, 이전 `ctp_rc`)를 검증합니다. 이중 패치 불일치(`changed_during_fetch`) 시에는 `provenance_conflict`를 기록하고 `engine_sha`와 `testcase_sha`를 비웁니다.
- **SQL 및 medium (`summary_info`)**: `^(.+):([^\s:]+)\s+([0-9]+)ms$` 패턴으로 리프 판정(`ok` -> `PASS`, `nok` -> `FAIL`)을 파싱하고 스위트 루트 카운터 `<suite>/:total passed failed`와 대조합니다.
- **Shell (JUnit XML + `test_status.data` + `plan/shard.list`)**: `ElementTree.fromstring()` 호출 전 `<!DOCTYPE`과 `<!ENTITY`를 차단합니다. 2026년 11월 파일명 변경에 맞춰 `test-results/linux_shell_64bit_optdebug.xml`(스킵 포함 전체 건수를 `testsuite/@tests`에 기록)과 구형 `test-results/test-shell.xml`(실행 건수만 기록)을 모두 처리합니다. `test_status.data` 합계를 검증하고 `plan/shard.list`와 JUnit 결과를 대조하되, 누락된 케이스를 `NOT_RUN`으로 만들어내지 않고 커버리지 공백으로 남깁니다.
- **잡 이름 및 스위트 변화**: `shard_job()`은 `shard <suite> <NN>`과 2026-11-17 재사용 워크플로우의 `<suite> / shard <suite> <NN>`을 모두 인식합니다. `test_sql_by_cci`(`sql_by_cci`)는 `UNSUPPORTED_SUITES`로 분류해 조회 시 종료 코드 `0`과 `UNSUPPORTED_SUITE`(`suite_not_collected`), `sync-data` 시 종료 코드 `2`(`unsupported_suite`)를 반환합니다.

## 저장소 및 스키마 설계

### 내용 기반 gzip 아카이브

`Archive`(`src/chronicle/storage.py`)는 모든 원본 결과 파일, GitHub 런 JSON, 탐색 응답, 실행 매니페스트를 `gzip.compress(data, mtime=0)`로 압축해 `objects/<sha[:2]>/<sha>.gz`에 저장합니다. 쓰기 시 접두사 디렉토리 안에 `tempfile.mkstemp`로 임시 파일을 만들어 flush와 `os.fsync` 후 `os.replace`로 원자 교체하고, `Archive.read()`로 해시를 재검증한 뒤 버킷 디렉토리와 `objects/`에 `os.fsync`를 수행합니다. 새 데이터 디렉토리는 `0700`, `history.sqlite3`와 `writer.lock`은 `0600` 권한으로 생성됩니다.

### SQLite WAL Layout v5

기존 호환을 위해 `SCHEMA_VERSION`은 `1`로 유지하고, 추가 조회 테이블과 인덱스를 `meta`의 `LAYOUT_VERSION = 5`로 추적합니다.

- **핵심 테이블 (7개)**: `meta`, `run`, `execution`, `testcase`, `observation`, `discovery`, `availability`.
- **파생 레이아웃 테이블 (5개)**: `run_summary`, `run_shard`, `discovery_run`, `discovery_indexed`, `run_queue`.
- **명시적 인덱스 (8개)**: `observation_history`, `execution_time`, `execution_run`, `execution_sha`, 부분 인덱스 `observation_failures`(`WHERE outcome IN ('FAIL','ERROR')`), `run_revisit`(`ON run(repository, revisit_at)`), `run_shard_run`, `discovery_run_discovery`.

읽기 전용 조회는 `?mode=ro` URI 모드와 `BEGIN`으로 일관된 WAL 스냅샷을 잡습니다. 파생 레이아웃 테이블이 없거나 `metadata_digest`가 달라진 구버전 인덱스에서는 `_runs()`와 `_selected_runs()`가 쓰기 없이 메모리 JSON 파싱으로 폴백합니다. `reparse()`는 `BEGIN IMMEDIATE` 단일 트랜잭션 안에서 `Index.ingest()`의 중첩 `SAVEPOINT ingest`를 사용해 모든 활성 번들의 해시 검증과 파싱이 끝난 뒤에야 `active` 플래그와 `meta.generation`을 원자적으로 전환합니다.

## 오프라인 조회 엔진과 판정 원칙

- **직교 지표 분리**: `status()`는 `status`(`FAILING`, `PASSING`, `MIXED`, `UNKNOWN`, `NOT_INDEXED`), `flakiness.assessment`(`SUSPECTED`, `NOT_OBSERVED`, `UNKNOWN`), `freshness.state`(`FRESH`, `STALE`, `UNKNOWN`)를 각각 독립적으로 계산합니다.
- **Flakiness 판정 조건**: `flakiness.assessment == "SUSPECTED"`는 `engine_sha`, `testcase_sha`, `build_mode`, `ctp_sha`, `platform`, `configuration_digest`, `execution_variant` 7개 필드가 모두 동일하고 서로 독립인 `PASS`와 `FAIL`/`ERROR` 쌍이 존재할 때만 내려집니다. 동일 런 안에서는 `_independent()`가 `attempt`, `job_id`, `shard`가 모두 존재하면서 그중 하나 이상이 달라야 독립 실행으로 인정합니다.
- **재수집 필요 여부와 `suggested_sync`**: `REFRESHABLE_REASONS`(8종: `discovery_incomplete`, `discovery_stale`, `discovery_freshness_unknown`, `not_indexed`, `metadata_stale`, `run_metadata_unknown`, `runs_in_progress`, `source_unreachable`)가 있을 때만 `needs_refresh = true`가 되며 `suggested_sync` argv 목록(대상 5건 이하 `--run`, `--missing` 큐 드레인, 또는 `--since`/`--until` 구간)을 생성합니다. `attempt_unresolved`, `provenance_unresolved`, `count_mismatch`, `observation_stale` 같은 구조적 사유는 `needs_refresh`를 켜지 않습니다.
- **이력 판정과 Git 조상 추적**: `history()`는 대상을 `SEEN_BEFORE`, `FIRST_OBSERVED_IN_WINDOW`, `UNKNOWN_HISTORY`로 분류합니다. `--ancestor-of`와 `--engine-repository`를 함께 주면 `_ancestor()`가 오프라인으로 `git -C <repo> merge-base --is-ancestor <sha> <target>`을 실행해 선행 실패를 `ancestors`, `same_branch`, `other_or_unknown_branch`로 묶습니다.
- **부분 인덱스 실행 계획 고정**: `--run`이나 `--pr` 필터 없이 전체 기간을 조회할 때 `Queries.failures()`는 `FROM observation o INDEXED BY observation_failures`를 지정해 수만 개 `execution` 행을 훑지 않고 실패 행만 바로 읽습니다.
- **부재와 attempt 한계**: 누락된 판정은 `PASS`가 되지 않습니다. 윈도우 내 모든 스냅샷이 실패 목록뿐이면 `absence()`가 `not_indexed_reason = "suite_failures_only"`를 반환합니다. `TCC_STORE_URL`이 재시도 간 런 디렉토리를 재사용하므로 다중 시도 런의 결과는 보존하되 attempt 귀속은 미확인 상태로 남깁니다.

## 읽기 전용 웹 UI와 실측 코퍼스 규모

`web.py`는 동일한 `Queries` 클래스를 읽기 전용 `ThreadingHTTPServer`(`_DualStackServer`, 듀얼 스택 지원 시 `IPV6_V6ONLY = 0`)로 감쌉니다. 기본 모드(`local=False`)에서는 `network.py`의 `interface_addresses()`가 `ip -j address show up`(`iproute2`)으로 링크-로컬을 제외한 활성 IPv4/IPv6 주소를 모아 `Host` 검증 허용 목록을 만듭니다. 모든 요청은 `Host`와 `Origin` 헤더를 검사하고, 32바이트 `secrets.token_urlsafe(32)` URL 토큰을 `303` 리다이렉트로 `HttpOnly; SameSite=Strict` 쿠키(`chronicle-<port>`)로 교환하며, `Cache-Control: no-store`와 엄격한 CSP(`default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'`)를 적용합니다.

| 엔드포인트 | 동작 및 HTTP 상태 코드 |
|---|---|
| `GET /`, `/app.css`, `/app.js` | `src/chronicle/static/`의 정적 SPA 자산 서빙 (`200`) |
| `GET /api/overview` | 색인된 런, 스냅샷, 테스트케이스, 커버리지 집계 (`200`) |
| `GET /api/cases` | 페이지 단위 테스트케이스 카탈로그 (`q`, `suite`, `failed_only`, `limit` 1..100, `offset`) (`200`, `400`) |
| `GET /api/coverage` | 탐색 및 샤드/결과 공백 리포트 (`200`, `400`) |
| `GET /api/history` | `coverage="full"` 기준 전체 테스트케이스 이력 (`200`, `400`, `AmbiguousIdentity` 시 `409`) |
| `GET /api/evidence` | 매니페스트 목록 또는 `?execution=ID&file=NAME` SHA-256 검증 원본 바이트 (`200`, `400`, `404`) |

미인증 요청은 `401`, 허용되지 않은 `Host`/`Origin`은 `403`, 인덱스 미초기화 또는 읽기 불가 시에는 `503`을 반환합니다.

저장소 실측 리포트 기준 검증 규모는 다음과 같습니다.

- **파일럿 코퍼스 ([docs/pilot.md](./docs/pilot.md))**: 4개 런, 72개 스냅샷, 39,422건의 명시적 판정. 10,000,000건 합성 SQLite 벤치마크(1,046,851,584바이트)에서 단일 테스트케이스 이력 조회 5회를 69.584~77.889ms에 완료했습니다.
- **확장 검증 코퍼스 ([docs/history-expansion.md](./docs/history-expansion.md))**: 368개 색인 런(370개 탐색), 7,327개 스냅샷, 2,518,123건의 관측, 21,993개 테스트케이스 식별자(`history.sqlite3` 767,655,936바이트, gzip 객체 27,205개 논리 크기 52,092,359바이트). 실패 전용 카탈로그 중앙값 12.531ms, `cbrd_27461` 이력 조회 중앙값 803.328ms를 기록했습니다.
