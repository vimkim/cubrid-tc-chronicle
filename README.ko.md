<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/hero-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/hero-light.svg">
    <img src="./assets/readme/hero-light.svg" width="100%" alt="cubrid-tc-chronicle 오프라인 CI 실패 이력 인덱스 및 웹 UI 파이프라인">
  </picture>
</p>

<p align="center"><a href="./README.md">English</a> · <strong>한국어</strong></p>

`cubrid-tc-chronicle`(`cubrid-tcc`)은 CUBRID GitHub Actions(`gha-ci`) 테스트케이스 결과와 PR 메타데이터를 로컬 SQLite WAL 데이터베이스와 SHA-256 gzip 아카이브에 적재하는 도구입니다. 팀원, AI 에이전트, 하위 도구는 네트워크 없이 CLI 또는 읽기 전용 로컬 웹 UI로 테스트케이스 상태, 간헐적 실패 의심 여부, 전체 실패 이력을 조회합니다.

## 동작 방식

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/how-it-works-light.svg">
    <img src="./assets/readme/how-it-works-light.svg" width="100%" alt="상류 gha-ci와 TCC_STORE_URL에서 오프라인 CLI 및 웹 UI까지 이어지는 cubrid-tc-chronicle 시스템 아키텍처">
  </picture>
</p>

수집기는 `gh` CLI로 `gha-ci` 워크플로우 런을 읽고 사내 결과 저장소(`TCC_STORE_URL`)에서 샤드 결과 파일을 받습니다. 순수 파서 v4는 셸 코드를 실행하지 않고 명시적 판정과 출처 메타데이터를 추출하며, 원본 바이트를 내용 기반 gzip 객체에 넣고 SQLite WAL Layout v5에 원자적으로 반영합니다. `status`, `history`, `failures`, `serve` 같은 조회 명령은 외부 서버 접속 없이 로컬 인덱스만 읽습니다.

| 도구 | 역할 | 상류 입력 | 소비자 |
|---|---|---|---|
| `cubrid-ci` | 단일 커밋 정밀 증거 수집기 및 오프라인 검증기 | GitHub Actions(`gha-ci`), 사내 CI 저장소 | 개발자, CI 감사 워크플로우, `cubrid-tcr`(`check --ci-attempt`) |
| `cubrid-tc-chronicle` (`cubrid-tcc`) | 다중 런 이력 실패 인덱서 및 읽기 전용 웹 UI | GitHub Actions(`gha-ci`)와 `TCC_STORE_URL`을 직접 수집 (`cubrid-ci` 번들은 수집하지 않음) | 엔지니어, AI 에이전트, `cubrid-tcr`(서브프로세스 JSON) |
| `cubrid-tc-registry` (`cubrid-tcr`) | 테스트케이스 지식, Known-Issue 규칙, 블로커 판정 관리 | `cubrid-tcc` JSON과 `cubrid-ci` 스위트 attempt 번들을 모두 소비 | 엔지니어, PR 분류, 릴리스 및 언블록 확인 |

모듈 구성, 수집 절차, SQLite 스키마, 판정 원칙은 [ARCHITECTURE.ko.md](./ARCHITECTURE.ko.md)에서 자세히 설명합니다.

## 빠른 시작

사전 요구사항: Linux, Python 3.12 이상, [`uv`](https://docs.astral.sh/uv/), [`just`](https://github.com/casey/just), 인증된 `gh` CLI, 그리고 수집 시점의 `TCC_STORE_URL` 네트워크 접근 권한.

```sh
just setup
just install   # 기본 main 체크아웃에서 실행해 cubrid-tcc와 에이전트 스킬 설치
cubrid-tcc sync-data --run 38868725373 --suite sql --revisit-limit 0
cubrid-tcc status cbrd_27461 --suite sql --json
```

`cubrid-tcc`와 `gh`가 `PATH`에 있고 `TCC_STORE_URL`을 설정했다면 `systemd --user` 타이머로 매시간 최근 `gha-ci` 런을 백그라운드에서 자동 수집할 수 있습니다.

```sh
just install-timer
systemctl --user enable --now cubrid-tcc-sync.timer
just timer-status
just timer-logs
```

## 실행 결과 예시

![cbrd_27461.sql 재발 이력을 표시하는 CUBRID TC Chronicle 읽기 전용 로컬 웹 UI](./docs/assets/web-ui.png)

체크인된 샤드 번들을 SQLite 인덱스 초기화 없이 오프라인으로 파싱한 결과입니다(`cubrid-tcc inspect tests/fixtures/medium-failure-recorded/bundle.json`):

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

[docs/history-expansion.md](./docs/history-expansion.md)에 기록된 368개 런 검증 코퍼스(스냅샷 7,327개, 관측 2,518,123건)에서 부분 실패 인덱스를 사용한 실패 전용 카탈로그 조회 중앙값은 12.531ms(최대 13.974ms), 단일 테스트케이스 이력 조회 중앙값은 803.328ms였습니다.

## 사용법과 설정

`--data-dir`, `--repository` 같은 전역 옵션은 서브커맨드 앞에 두고, `--json`은 앞뒤 어디에 두어도 됩니다. `--json`을 주면 모든 결과와 오류가 `stdout`에 단일 JSON 문서로 출력되고 진행 로그는 `stderr`로 나갑니다.

### 서브커맨드

| 명령어 | 용도 | 주요 옵션 |
|---|---|---|
| `sync-data` | GitHub과 `TCC_STORE_URL`에서 런 수집 (기본 최근 24시간) | `--run`, `--since`/`--until`, `--missing`, `--pr-metadata-only`, `--suite`, `--store`, `--request-budget`, `--revisit-limit`, `--force`, `--if-locked-skip`, `--only-host` |
| `status <CASE>` | 최신 판정, flakiness, 신선도, 요약 커버리지 조회 (기본 14일) | `--suite`, `--variant`, `--branch`, `--engine`, `--pr`, `--days`, `--since`/`--until`, `--max-age-hours`, `--limit` |
| `failures` | 부분 실패 인덱스로 런, PR, 최근 일수 기준 `FAIL`/`ERROR` 목록 조회 | `--pr`, `--run`, `--case`, `--suite`, `--days`, `--since`/`--until`, `--latest-run`, `--limit` |
| `find <TERM>` | 티켓, 파일명, 경로 조각으로 variant를 합치지 않고 후보 탐색 | `--suite`, `--variant`, `--coverage` |
| `history <CASE>` | 기간 제한 없이 보존된 전체 관측과 선행 실패 조회 | `--commits`, `--runs`, `--suite`, `--outcome`, `--ancestor-of`, `--engine-repository`, `--coverage` |
| `explain` | 선택한 실패(`--run` 또는 `--execution`)와 이전 실패 비교 | `--case`, `--run`, `--execution`, `--ordinal`, `--suite`, `--ancestor-of`, `--engine-repository` |
| `coverage` | 발견 누락, 미수집 런/샤드, 파일 접근 실패, 출처 공백 점검 | `--since`, `--until`, `--suite` |
| `evidence` | 스냅샷의 보존 파일 목록 출력 또는 해시 검증 후 원본 바이트 출력 | `--execution`, `--file` |
| `reparse` | 보존 객체 해시를 검증하고 파서 v4로 활성 관측 재파싱 | `--json` |
| `migrate` | Layout v5 조회 테이블(`run_summary`, `run_shard`, `run_queue`, `run_revisit`) 백필 | `--json` |
| `inspect <bundle.json>` | 인덱스를 초기화하거나 변경하지 않고 로컬 번들 오프라인 파싱 | `--json` |
| `serve` | 읽기 전용 로컬 웹 UI 실행 (loopback 전용 `--local`, 기본 포트 `8765`) | `--port`, `--local` |

구버전 `cubrid-tcc sync`는 `sync-data`의 하위 호환 별칭으로 남아 있으며 실행 시 `stderr`에 마이그레이션 안내를 출력합니다.

### 종료 코드와 스위트 처리

- **종료 코드 `0`**: 명령 성공. `FAILING`, `UNKNOWN`, `NOT_INDEXED`, `UNSUPPORTED_SUITE`, 빈 조회 결과도 조회 자체는 성공이므로 `0`을 반환합니다.
- **종료 코드 `2`**: 잘못된 인자(`usage_error`), 운영 또는 수집 실패(`operational_error`), `sync-data`에 미지원 스위트 전달(`unsupported_suite`).
- **종료 코드 `3`**: 모호한 테스트케이스 이름 또는 발생 건(`ambiguous_identity`, `candidate_count`와 `candidates` 반환).
- **스위트**: `--suite`는 `sql`, `medium`, `shell`과 CI 잡 이름 `test_sql`, `test_medium`, `test_shell`을 모두 받습니다. `test_sql_by_cci`(`sql_by_cci`)는 수집하지 않으므로 조회 명령은 `0`과 `UNSUPPORTED_SUITE`(`reasons: ["suite_not_collected"]`)를 반환하고 `sync-data`는 `2`로 종료합니다.

### 환경 변수, `sync.env`, 웹 UI 인증

- `TCC_DATA_DIR`: 로컬 인덱스 디렉토리 (기본값 `${XDG_DATA_HOME:-$HOME/.local/share}/cubrid-tc-chronicle`, 디렉토리 `0700`, DB/락 파일 `0600` 생성).
- `TCC_STORE_URL`: 자격 증명이나 쿼리 문자열이 없는 사내 결과 저장소 HTTP(S) 기본 URL.
- `TCC_SYNC_HOST`: 지정한 호스트가 아니면 네트워크 호출 없이 종료 코드 `0`으로 건너뛰는 호스트 보호 장치.
- `${XDG_CONFIG_HOME:-$HOME/.config}/cubrid-tc-chronicle/sync.env`: `sync-data`와 `cubrid-tcc-sync.service`가 읽는 `NAME=value` 설정 파일.
- **웹 UI 인증**: `cubrid-tcc serve`는 `iproute2`(`ip -j address show up`)로 활성 LAN, VPN, 루프백 주소를 찾아 가능하면 듀얼 스택으로 바인딩하고, `Host`와 `Origin`을 검사하며, 브라우저를 열지 않고 일회용 토큰 URL을 출력합니다. URL에 접속하면 32바이트 토큰을 `HttpOnly`, `SameSite=Strict` 세션 쿠키로 교환해 `303` 리다이렉트하고 엄격한 CSP 헤더를 적용합니다.

### 증거 원칙과 한계

- **독립 보고**: `status`, `flakiness.assessment`, `freshness.state`는 서로 독립입니다. 나중에 `PASS`가 들어와도 과거 실패는 지워지지 않으며, 서로 다른 커밋이나 알 수 없는 실행 맥락의 혼재는 flakiness 근거가 되지 않습니다.
- **부재는 `PASS`가 아님**: 파서 v4(`PARSER_VERSION = 4`)는 누락된 shell 판정을 임의의 `NOT_RUN`으로 만들지 않고 커버리지 공백으로 보존합니다.
- **이력 판정**: 범위 내 선행 테스트케이스 실패가 있으면 `SEEN_BEFORE`, 선행 실패가 없고 발견/결과 윈도우가 완전하면 `FIRST_OBSERVED_IN_WINDOW`, 누락이나 순서 불확실성이 있으면 `UNKNOWN_HISTORY`를 반환합니다.
- **상류 디렉토리 재사용**: `TCC_STORE_URL`이 재시도 간 런 디렉토리를 재사용하기 때문에, 다중 시도가 있는 런에서는 결과 판정을 보존하되 실행 attempt 귀속은 미확인 상태로 남깁니다.

## 아키텍처와 개발

전체 설계와 구현 세부 사항은 [ARCHITECTURE.ko.md](./ARCHITECTURE.ko.md)와 [ARCHITECTURE.md](./ARCHITECTURE.md)에 정리되어 있습니다. 주제별 문서는 [docs/cli.md](./docs/cli.md), [docs/web.md](./docs/web.md), [docs/design.md](./docs/design.md), [docs/pilot.md](./docs/pilot.md), [docs/history-expansion.md](./docs/history-expansion.md), [docs/cubrid-evidence.md](./docs/cubrid-evidence.md), [docs/github-evidence.md](./docs/github-evidence.md)를 참고하세요.

```sh
just check             # ruff check, ruff format --check, unittest (154개 테스트)
just browser-setup     # 선택 사항: Playwright 브라우저 의존성 설치
just browser-check     # 헤드리스 Chromium 기반 웹 UI 종단간 검증
just readme-diagrams   # assets/*/source/*.json에서 Archify SVG 재생성
just build             # sdist와 wheel 빌드
```

`just install`(별칭 `just sync`)은 `uv tool install --reinstall .`과 `just install-skills`를 실행해 `skills/cubrid-tcc`를 `~/.agents/skills`에 복사하고 `~/.claude/skills`, `~/.codex/skills`, `~/.gemini/config/skills`에 심볼릭 링크를 연결합니다.

라이선스: `cubrid-tc-chronicle`(버전 `0.3.0`, 서드파티 런타임 의존성 0개)에는 아직 `LICENSE` 파일과 `pyproject.toml`의 license 필드가 없습니다.
