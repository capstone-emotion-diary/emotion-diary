# 의존성 취약점 영향 분석 (2026-10)

- 분석일: 2026-10-27
- 기준: `develop`(a83356f) + `feat/privacy-filter` 브랜치의 `ai/requirements-privacy-filter.txt`
- 도구: `npm audit`(app/), `pip-audit 2.10.1`(ai/ requirements 4개, `ai/.venv` 설치 패키지)
- GitHub Dependabot 목록은 gh CLI가 없어 직접 조회하지 못했다. push 시 안내된 개수(심각 1·높음 3·보통 1)와 아래 npm 원인 경고 5개의 개수가 같다.
- backend/(Gradle)는 이번 도구로 검사하지 않았다.

## 요약

| # | 심각도 | 패키지 | 영역 | 실행 시점 | 취약 기능 사용 | 업그레이드 | 추천 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | **critical** | shell-quote 1.10.0 | app/ (Expo 개발 도구) | 개발 | 아니오 (`parse`만 사용, 취약점은 `quote`) | 쉬움 (lockfile, 1.x 범위) | 지금 고침 |
| 2 | **high** | node-forge 1.4.0 | app/ (Expo CLI) | 개발 | 아니오 (expo-updates 코드 서명 미설정) | 쉬움 (lockfile, 1.x 범위) | 지금 고침 |
| 3 | **high** | source-map-js 1.2.1 | app/ (Metro CSS 처리) | 빌드 | 아니오 (CSS 파일 없음) | 쉬움 (lockfile, 1.x 범위) | 지금 고침 |
| 4 | **high** | zod 4.6.5 / 3.25.76 | app/ (ESLint, Expo CLI) | 개발 | 아니오 (외부 입력 검증 없음) | 4.x 쉬움 / 3.x 불가 | 4.x 지금, 3.x 나중 |
| 5 | moderate | uuid 7.0.3 | app/ (Expo prebuild) | 빌드 | 아니오 (`v4`만 사용) | 어려움 (메이저 7→11) | 영향 없음 |
| 6 | (미표시) | filelock 3.32.3 | ai/ 로컬 가상환경 | 실행(라이브러리 내부) | 사실상 아니오 (오프라인 로딩) | 쉬움 (고정값과 충돌 없음) | 나중에 고침 |
| 7 | (미표시) | pip 25.0.1 | 개발 도구 | 설치 시 | 설치 과정 전체 | 쉬움 | 지금 고침 (로컬만) |
| 8 | (미표시) | setuptools 78.1.0 | 개발 도구 | 설치·빌드 | 아니오 | 쉬움 | pip과 함께 |

1~5는 `app/package-lock.json` 안의 간접 의존성이다. Dependabot 경고 대상일 가능성이 높다. 6~8은 저장소 매니페스트에 없고 `ai/.venv`에만 있어 Dependabot에는 나오지 않는다.

우리 코드(`app/App.tsx`, `app/index.ts`, `app/eslint.config.js`, `ai/`, `backend/src`)에서 위 패키지를 직접 import하거나 호출하는 곳은 없다(저장소 검색 결과 0건).

## app/ (npm)

### 1. shell-quote — critical — GHSA-pqg4-j6r4-53mv / CVE-2026-102422

- **영역**: app/. 경로는 `react-native` → `react-devtools-core@6.1.5` → `shell-quote@1.10.0`이다.
- **실행 시점**: 개발 시점이다. React DevTools가 "에디터에서 열기"를 처리하는 Node 쪽 코드이고, 앱 번들에는 들어가지 않는다.
- **취약 기능 사용**: 사용하지 않는다. 취약점은 `quote()`가 줄바꿈 문자를 처리할 때 생기는 명령어 주입이다. react-devtools-core는 `parse`만 쓴다.
  - `react-devtools-core@6.1.5` `dist/standalone.js.map` → `src/editor.js:13` `import {parse} from 'shell-quote'`
  - 같은 파일 `src/editor.js:80` `parse(process.env.REACT_EDITOR)`. 입력이 개발자 PC의 환경변수다.
- **업그레이드**: 쉽다. 부모 패키지의 요구 범위가 `^1.6.1`이라 1.11.0(최신 1.12.0)이 범위 안에 있다. lockfile만 갱신하면 되고 메이저 변경은 없다.
- **추천**: 지금 고침. 실제 영향은 없지만 critical이라 경고를 없애는 비용이 작다.

### 2. node-forge — high — GHSA-86w9-cpqp-85rv / CVE-2026-85393

- **영역**: app/. 경로는 `expo` → `@expo/cli@57.0.25` → `@expo/code-signing-certificates@0.0.6` → `node-forge@1.4.0`이다.
- **실행 시점**: 개발 시점이다. Expo 개발 서버가 expo-updates 매니페스트에 서명할 때, 그리고 iOS 실행 시 인증서를 확인할 때 쓰인다.
- **취약 기능 사용**: 사용하지 않는다. 취약점은 RSA PKCS#1 v1.5 서명 검증이 형식이 어긋난 서명도 통과시키는 문제다.
  - `@expo/code-signing-certificates` `build/main.js:176,203,246`에서 `verify()`를 호출한다. 자기 인증서와 서명을 자체 확인하는 용도다.
  - `@expo/cli` `build/src/utils/codesigning.js:258`은 `exp.updates.codeSigningCertificate`가 있을 때만 동작한다. `app/app.json`에는 `updates` 설정이 없고, `package.json`에 expo-updates도 없다.
- **업그레이드**: 쉽다. 요구 범위가 `^1.3.3`/`^1.4.0`이고 최신은 1.4.2다. 어드바이저리의 취약 범위가 `<=1.4.0`이라 1.4.1 이상은 범위 밖이다. 다만 GitHub DB에 "고쳐진 버전"이 비어 있어서 갱신 후 `npm audit`로 다시 확인해야 한다.
- **추천**: 지금 고침 (lockfile 갱신).

### 3. source-map-js — high — GHSA-68fv-2mgg-jv7q / CVE-2026-93749

- **영역**: app/. 경로는 `expo` → `@expo/metro-config` → `postcss@8.5.28` → `source-map-js@1.2.1`이다.
- **실행 시점**: 빌드 시점이다. Metro 번들러가 CSS를 처리할 때 쓰인다.
- **취약 기능 사용**: 사용하지 않는다. 취약점은 조작된 "인덱스형 소스맵"이 들어오면 처리가 멈추는 서비스 거부(DoS)다.
  - `postcss` `lib/input.js:5`, `lib/previous-map.js:5`에서 `SourceMapConsumer`를 쓴다. CSS 입력이 있어야 동작한다.
  - `app/`에는 `.css`/`.scss` 파일이 없다.
- **업그레이드**: 쉽다. 요구 범위가 `^1.2.1`이라 1.2.2는 lockfile만 갱신하면 된다.
- **추천**: 지금 고침.

### 4. zod — high — GHSA-mrhx-c7xc-m3w5 / CVE-2023-54404

설치본이 2개이고 상황이 다르다.

| 설치 위치 | 버전 | 끌고 온 패키지 | lockfile dev 표시 |
| --- | --- | --- | --- |
| `node_modules/zod` | 4.6.5 | `eslint-config-expo` → `eslint-plugin-react-hooks@7.1.1`, `zod-validation-error` | dev=true |
| `node_modules/expo/node_modules/zod` | 3.25.76 | `@expo/cli@57.0.25` | dev=false (Expo CLI) |

- **실행 시점**: 둘 다 개발 시점이다. 각각 ESLint 실행 때와 Expo CLI 실행 때 쓰인다.
- **취약 기능 사용**: 사용하지 않는다. 취약점은 크기 제한이 걸린 컬렉션을 검증할 때, 지나치게 큰 입력이면 메모리가 고갈되는 문제다. 검증 대상이 우리 저장소의 설정 파일과 CLI 입력뿐이고, 외부 사용자 입력은 없다.
- **업그레이드**
  - 4.6.5 → 4.6.6 이상(최신 4.6.7): 요구 범위가 `^3.25.0 || ^4.0.0`이라 lockfile만 갱신하면 된다. 쉽다.
  - 3.25.76: zod 3.x에는 패치 버전이 없다(`<4.6.6` 전체가 취약). `@expo/cli`가 `^3.25.76`을 요구하고, 최신 `@expo/cli@58.1.15`도 마찬가지다. zod 4로 강제(overrides)하면 메이저 API가 바뀌어 Expo CLI가 깨질 위험이 있다. Expo 쪽 수정을 기다려야 한다.
- **추천**: 4.x는 지금 고침. 3.x는 나중에 고침(Expo 업데이트 대기).

### 5. uuid — moderate — GHSA-w5hq-g745-h8pq / CVE-2026-41907

- **영역**: app/. 경로는 `expo` → `@expo/config-plugins@57.0.9` → `xcode@3.0.1` → `uuid@7.0.3`이다.
- **실행 시점**: 빌드 시점이다. `expo prebuild`가 iOS 프로젝트 파일을 수정할 때 쓰인다.
- **취약 기능 사용**: 사용하지 않는다. 취약점은 v3/v5/v6에 `buf` 인자를 줄 때 경계 검사가 빠진 문제다.
  - `xcode@3.0.1` `lib/pbxProject.js:22` `require('uuid')`, `lib/pbxProject.js:90` `uuid.v4()`. v4만 쓴다.
- **업그레이드**: 어렵다. `xcode`가 `^7.0.3`을 요구해서 11.1.1로 가면 메이저가 4단계 바뀐다. overrides로 강제하면 위험하다. 최신 `xcode@4.0.0`은 uuid 의존성이 없지만 `@expo/config-plugins`의 선택에 달려 있다.
- **추천**: 영향 없음. 취약한 함수(v3/v5/v6 + buf)를 호출하는 경로가 없다. Expo 업데이트로 자연스럽게 해소되기를 기다린다.

### npm 공통 주의

- `npm audit fix --force`를 실행하지 않는다. expo를 57 → **54로 내리라고** 제안하는데, 메이저 다운그레이드라 앱이 깨질 수 있다.
- 1~4(4.x)는 `npm update <패키지>` 또는 lockfile 재생성으로 범위 안에서만 올린다. 그 뒤 `npm run check`와 `npx expo-doctor`로 확인한다.

## ai/ (Python)

### requirements 파일

| 파일 | 결과 |
| --- | --- |
| `ai/requirements.txt` | 취약점 없음 |
| `ai/requirements-dev.txt` | 취약점 없음 |
| `ai/requirements-privacy.txt` (`tokenizers==0.22.2` 등, NER) | 취약점 없음 |
| `ai/requirements-privacy-filter.txt` (feat/privacy-filter, `torch==2.14.1`, `transformers==5.15.1`) | 취약점 없음 |

- **고정값 충돌**: 아래 6~8의 업그레이드는 모두 `tokenizers==0.22.2`, `transformers==5.15.1`과 충돌하지 않는다. `pip install --dry-run filelock==4.2.1 setuptools==84.1.0 -r requirements-privacy.txt -r requirements-privacy-filter.txt`로 확인했다.
- **torch 검사 불가**: 설치된 `torch 2.14.1+cpu`는 PyPI에 없는 CPU 전용 빌드라 pip-audit가 검사하지 못했다.
- **인코딩**: `requirements-privacy-filter.txt`의 한글 주석 때문에 한국어 Windows(cp949)에서 pip-audit가 읽기에 실패한다. `PYTHONUTF8=1`을 주면 검사된다. `pip install`은 정상 동작한다.

### 6. filelock 3.32.3 — GHSA-v4x8-3wr5-3wq8, GHSA-9vhv-jxww-xfm5, GHSA-567q-5qvw-pf92 (CVE-2026-112940/112913/112907)

- **영역**: ai/ 로컬 가상환경(`ai/.venv`)이다. `torch`(`filelock`, 범위 없음)와 `huggingface_hub`(`filelock>=3.10.0`)가 끌고 왔다.
- **원인**: torch를 CPU 전용 인덱스(`--index-url https://download.pytorch.org/whl/cpu`)로 설치하면 의존성도 그 인덱스에서 받는다. 그래서 구버전 filelock이 깔린다. PyPI 기준으로 requirements를 검사하면 최신 filelock으로 풀리기 때문에 매니페스트 검사에는 나오지 않는다.
- **실행 시점**: 실행 시점에 라이브러리 내부에서 쓰인다.
- **취약 기능 사용**: 사실상 사용하지 않는다. 취약점은 Windows에서 `ReadWriteLock`, `SoftFileLock` 계열 잠금의 권한·경로 처리 문제다.
  - `huggingface_hub/utils/_fixes.py:109`는 flock을 지원하지 않는 파일시스템일 때 `SoftFileLock`으로 대체한다. `utils/_shared_blobs.py:341`도 `SoftFileLock`을 쓴다. 둘 다 Hub에서 캐시로 다운로드할 때의 경로다.
  - 우리 코드는 `privmask/privacy_filter.py:152`에서 `HF_HUB_OFFLINE=1`을 설정하고, `:162-166`에서 `local_files_only=True`로 로컬 폴더만 읽는다. 모델 다운로드는 `scripts/setup_local_model.py:53`의 `urllib`로 하고 Hub 캐시를 거치지 않는다.
- **업그레이드**: 쉽다. 3.x → 4.2.1은 메이저 변경이지만 요구 범위와 충돌이 없다(dry-run 확인).
- **추천**: 나중에 고침. 설치 안내에 `python -m pip install -U filelock` 한 줄을 추가하거나, torch 설치를 `--extra-index-url` 방식으로 바꾸는 것을 검토한다.

### 7. pip 25.0.1 — CVE-2025-8869, CVE-2026-1703, CVE-2026-3219, CVE-2026-6357, CVE-2026-8643, CVE-2026-13346

- **영역**: 개발 도구(`ai/.venv`)다.
- **실행 시점**: 패키지 설치 시점이다.
- **취약 기능 사용**: 해당한다. 모두 조작된 tar/wheel 파일이나 인덱스 URL로 설치 위치 밖에 파일이 쓰이는 류의 문제다. 패키지를 설치할 때마다 노출된다. 우리 requirements는 버전만 고정하고 해시는 고정하지 않는다.
- **업그레이드**: 쉽다. `python -m pip install -U pip`(26.2 이상)으로 끝나고 저장소 변경은 없다.
- **추천**: 지금 고침(로컬). Docker 이미지(`ai/Dockerfile:1`, `python:3.11-slim-bookworm`)에 들어 있는 pip 버전은 따로 확인이 필요하다.

### 8. setuptools 78.1.0 — CVE-2025-47273, CVE-2026-59890, GHSA-xmj3-9gf7-h52w

- **영역**: 개발 도구(`ai/.venv`)다. torch가 `setuptools>=77.0.3`을 요구한다.
- **실행 시점**: 설치·빌드 시점이다.
- **취약 기능 사용**: 사용하지 않는다. 취약점은 `PackageIndex`(easy_install 계열)의 경로 조작, Windows에서 wheel의 `namespace_packages.txt` 처리 문제다. 우리는 `pip install -e .`으로 자기 코드만 빌드한다(`ai/pyproject.toml`, `setuptools>=68`).
- **업그레이드**: 쉽다. 84.1.0은 torch(`>=77.0.3`)·pyproject(`>=68`)와 충돌하지 않는다(dry-run 확인).
- **추천**: pip을 올릴 때 함께 올린다.

## backend/

Gradle(Java) 프로젝트라 npm audit, pip-audit 대상이 아니다. 별도 도구(OWASP dependency-check 등)나 Dependabot 목록으로 확인해야 한다.

## 조치 결과 (2026-10-27, `fix/dependabot-alerts`)

### 고친 것

`app/package-lock.json`만 갱신했다. 명령은 `npm update shell-quote node-forge source-map-js zod --package-lock-only`이고, `npm audit fix --force`는 쓰지 않았다. `package.json`은 바뀌지 않았고 메이저 변경도 없다.

| 경고 | 패키지 | 변경 | 범위 근거 |
| --- | --- | --- | --- |
| GHSA-pqg4-j6r4-53mv (critical) | shell-quote | 1.10.0 → 1.12.0 | `react-devtools-core`: `^1.6.1` |
| GHSA-86w9-cpqp-85rv (high) | node-forge | 1.4.0 → 1.4.2 | `@expo/cli`·`@expo/code-signing-certificates`: `^1.3.3`/`^1.4.0` |
| GHSA-68fv-2mgg-jv7q (high) | source-map-js | 1.2.1 → 1.2.2 | `postcss`: `^1.2.1` |
| GHSA-mrhx-c7xc-m3w5 (high) | zod (루트, ESLint용) | 4.6.5 → 4.6.7 | `eslint-plugin-react-hooks`·`zod-validation-error`: `^3.25.0 \|\| ^4.0.0` |

- **npm audit**: 9개(심각 1, 높음 5, 보통 3)에서 6개(심각 0, 높음 3, 보통 3)로 줄었다. 남은 6개의 원인은 아래 보류 1건과 영향 없음 1건이다. 나머지 4건(`expo`, `@expo/cli`, `@expo/config-plugins`, `xcode`)은 이 둘이 연쇄로 표시된 것이다.
- **로컬 가상환경**: `ai/.venv`의 pip 25.0.1 → 26.2.2, setuptools 78.1.0 → 84.2.1로 올렸다(저장소 변경 없음). `pip check`에서 충돌이 없었다.

### 보류한 것

| 경고 | 패키지 | 이유 |
| --- | --- | --- |
| GHSA-mrhx-c7xc-m3w5 (high) | zod 3.25.76 (`expo/node_modules/zod`) | zod 3.x에는 패치가 없다. `@expo/cli`가 `^3.25.76`을 요구하고 최신 58.1.15도 같다. zod 4로 강제하면 메이저 API 변경으로 Expo CLI가 깨질 위험이 있다. 개발 시점 CLI이고 외부 입력 검증에 쓰지 않는다. Expo 업데이트를 기다린다. |
| (Dependabot 대상 아님) | filelock 3.32.3 (`ai/.venv`) | CPU torch 설치 경로에서 생긴 로컬 문제다. 오프라인 로딩이라 취약 경로를 타지 않는다. Privacy Filter 후속 작업에서 설치 안내로 처리한다. |

### 영향 없음으로 판단한 것

| 경고 | 패키지 | 근거 |
| --- | --- | --- |
| GHSA-w5hq-g745-h8pq (moderate) | uuid 7.0.3 | 취약 기능은 v3/v5/v6 + `buf` 인자다. 유일한 사용처 `xcode@3.0.1`은 `lib/pbxProject.js:90`에서 `uuid.v4()`만 호출한다. 고치려면 `xcode`의 `^7.0.3` 범위를 넘는 메이저 강제(7→11)가 필요하다. |

### 테스트 결과

| 영역 | 검사 | 결과 |
| --- | --- | --- |
| ai/ | `pytest` | 11 passed (develop 기준 기존 테스트) |
| ai/ | `ruff check`, `ruff format --check`, `compileall main.py` | 통과 |
| app/ | `npm ci` 후 `eslint --max-warnings=0` | 통과 |
| app/ | `tsc --noEmit` | 통과 |
| app/ | `prettier --check` | 로컬 실패. 원인은 `core.autocrlf=true`로 받은 CRLF 줄바꿈이고, `--end-of-line auto`로는 모두 통과한다. 이번 변경과 무관하다. |
| app/ | `npx expo-doctor` | 1건 실패: `expo` 57.0.23(고정)과 SDK 최신 패치 57.0.31 차이. 기존 상태이고 범위 밖이다. |
| backend/ | `gradlew test` | 실행하지 못했다. JDK 21이 없고(JDK 8만 설치, `JAVA_HOME` 미설정), Docker·PostgreSQL이 꺼져 있다. 이 브랜치는 backend/를 바꾸지 않는다. CI 결과로 확인한다. |
