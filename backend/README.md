# 서비스 서버

## 앱 계정과 AI 접근

앱은 Spring의 `POST /api/auth/register`와 `POST /api/auth/login`에 `email`, `password`를 보내고 `user`, `access_token`, `token_type`, `expires_in`, `refresh_token`을 받습니다. `POST /api/auth/refresh`는 `{"refresh_token": "..."}`을 한 번만 수락해 두 토큰을 교체합니다. 같은 형식의 `POST /api/auth/logout`은 해당 기기의 갱신 세션 전체를 폐기합니다. `GET /api/auth/me`는 Bearer 접근 토큰으로 계정을 확인합니다. 계정, 세션, 해시한 갱신 자격, 서명키는 Flyway가 관리하는 PostgreSQL `diary_accounts` 스키마에 보관됩니다. 운영 DB와 백업에 대한 접근은 서명키 접근 권한으로 관리합니다.

FastAPI는 `AUTH_JWKS_URL`이 가리키는 Spring `/.well-known/jwks.json`의 공개키로 서명, 발행자, 대상, 유효시간과 권한을 검사합니다. 운영 서버 간에는 HTTPS 주소를 지정합니다. 앱은 접근 토큰만 FastAPI에 보냅니다. 접근 토큰은 10분 동안 유효합니다. 로그아웃 이후 갱신할 수 없으며 이미 발급된 접근 토큰은 FastAPI에서 만료 시까지 유효합니다. 웹 앱 출처는 두 서버의 `AUTH_ALLOWED_ORIGINS`에 쉼표로 구분하여 등록합니다.

서명키 교체 시 새 키 ID를 먼저 `AUTH_ADDITIONAL_KEY_IDS`에 넣어 공개합니다. JWKS 캐시 시간인 60초가 지난 뒤 `AUTH_SIGNING_KEY_ID`를 새 키로 바꾸고 기존 키를 추가 키 목록에 남깁니다. 마지막 이전 토큰의 만료 후 기존 키를 목록에서 제거합니다. 여러 Spring 인스턴스는 DB와 키 설정을 공유합니다.

기존 한 사용자 CLI는 명시적으로 설정한 `CONVERSATION_SERVER_TOKEN`과 기존 범위로 동작합니다. 계정 ID의 `account_` 접두사는 예약되어 있어 기존 시연 데이터가 신규 계정으로 귀속되지 않습니다. 독립된 `/v1/memory` API는 내부 서비스용 `PRIVMASK_SERVER_TOKEN`만 수락합니다.

- Java 21 / Spring Boot 3.5.16
- Gradle Wrapper 8.14.3 / Groovy
- 기본 패키지: `com.capstone.emotiondiary`

## Docker로 백엔드와 DB 실행

Docker와 Docker Compose v2를 실행한 상태에서 저장소 최상위 폴더의 `.env.example`을 `.env`로 복사하고 `POSTGRES_PASSWORD`를 입력합니다.
복사 명령은 [로컬 DB 실행 안내](../docs/local-db.md)를 참고합니다.

저장소 최상위 폴더에서 실행합니다.

```bash
docker compose up --build -d --wait
docker compose ps
```

DB와 백엔드가 모두 `healthy`이면 실행 준비가 된 것입니다.
브라우저에서 `http://127.0.0.1:8080/actuator/health`를 열어 `{"status":"UP"}` 응답을 확인합니다.
이 상태 확인에는 PostgreSQL 연결 확인도 포함되며, 세부 접속 정보는 응답에 표시하지 않습니다.

- 백엔드 포트는 `.env`의 `BACKEND_PORT`로 변경합니다. 변경한 포트로 접속합니다.
- 호스트에 공개하는 포트는 내 컴퓨터에서만 접속할 수 있습니다.
- Compose는 `.env`의 DB 계정·비밀번호를 백엔드 컨테이너에 전달합니다.
- 컨테이너 간 DB 접속 주소는 항상 `db:5432`입니다. 호스트의 `POSTGRES_HOST`·`POSTGRES_PORT`와 구분합니다.
- Java 21과 Gradle 빌드는 Docker 안에서 수행합니다. 로컬 Java 설치는 필요하지 않습니다.
- 소스나 빌드 설정을 변경하면 위 명령을 다시 실행해 이미지를 빌드합니다.
- 로컬 Java 실행과 Docker 실행을 동시에 사용할 때는 백엔드 포트가 겹치지 않게 합니다.

로그 확인 및 종료:

```bash
docker compose logs -f backend
docker compose down
```

`down`은 DB 데이터를 유지합니다. `down -v`는 데이터 볼륨까지 삭제합니다.
컨테이너에서 DB가 준비되기를 기다린 뒤 백엔드를 시작하며, 실행 프로세스는 일반 사용자 권한을 사용합니다.

## 로컬 Java 실행 시 PostgreSQL 연결

[로컬 DB 실행 안내](../docs/local-db.md)에 따라 PostgreSQL을 실행합니다.
Spring Boot 실행 시 `local` 프로필을 사용하며, 접속 정보는 실행 프로세스의 환경변수에서 읽습니다.

| 환경변수 | 기본값 |
| --- | --- |
| `POSTGRES_HOST` | `127.0.0.1` |
| `POSTGRES_PORT` | `5432` |
| `POSTGRES_DB` | `emotion_diary` |
| `POSTGRES_USER` | `emotion_diary` |
| `POSTGRES_PASSWORD` | 필수 입력 |

백엔드를 Java로 직접 실행할 때, Spring Boot는 최상위 `.env` 파일을 자동으로 읽지 않습니다.
백엔드를 실행할 터미널 또는 IDE의 실행 설정에도 같은 접속 정보를 지정합니다.
기본값과 다른 DB 이름·계정·포트를 사용했다면 해당 환경변수도 함께 설정합니다.

## 로컬 Java로 실행

아래 명령은 `backend` 폴더에서 실행합니다.

Windows PowerShell에서는 `.env`에 지정한 DB 비밀번호를 입력합니다. 입력값은 화면에 표시하지 않습니다.

```powershell
$dbCredential = Get-Credential -UserName emotion_diary -Message '로컬 PostgreSQL 계정과 비밀번호'
$env:POSTGRES_USER = $dbCredential.UserName
$env:POSTGRES_PASSWORD = $dbCredential.GetNetworkCredential().Password
.\gradlew.bat bootRun --args='--spring.profiles.active=local'
```

Linux/macOS의 Bash에서는 같은 비밀번호를 입력합니다.

```bash
read -r -s -p "PostgreSQL password: " POSTGRES_PASSWORD
export POSTGRES_PASSWORD
./gradlew bootRun --args='--spring.profiles.active=local'
```

기본값 변경 예시:

```powershell
$env:POSTGRES_PORT = '5433'
$env:POSTGRES_DB = 'emotion_diary'
```

```bash
export POSTGRES_PORT=5433
export POSTGRES_DB=emotion_diary
```

이 값들은 `bootRun` 또는 테스트 명령을 실행하기 전에 설정합니다.
IDE에서는 환경변수와 함께 활성 프로필을 `local`로 지정합니다.

## 코드 검사 및 테스트

DB를 실행하고 위 환경변수를 설정한 상태에서 실행합니다.

```bash
./gradlew spotlessApply
./gradlew spotlessCheck test bootJar
```

Windows PowerShell에서는 `./gradlew` 대신 `.\gradlew.bat`를 사용합니다.

연결 테스트는 `local` 프로필을 활성화하고 실제 PostgreSQL에 `SELECT 1` 쿼리를 실행합니다.
GitHub Actions는 테스트 전용 PostgreSQL 17 컨테이너를 사용합니다.
로컬에서 환경변수를 바꾼 뒤 연결 테스트를 다시 확인하려면 `./gradlew test --rerun-tasks`를 사용합니다.

## FastAPI 통신 확인

백엔드의 `GET /api/ai/health`는 FastAPI의 `GET /health`를 호출합니다.
전체 Compose를 실행한 뒤 `http://127.0.0.1:8080/api/ai/health`에서 `{"status":"UP"}` 응답을 확인합니다.

| 환경변수 | 로컬 Java 기본값 | Compose |
| --- | --- | --- |
| `AI_BASE_URL` | `http://127.0.0.1:8000` | `http://ai:8000` |
| `AI_CONNECT_TIMEOUT` | `2s` | `.env`로 변경 가능 |
| `AI_READ_TIMEOUT` | `3s` | `.env`로 변경 가능 |

로컬 Java 실행 시에는 위 환경변수를 터미널 또는 IDE에서 지정합니다.
AI 공개 포트를 변경했다면 로컬 Java의 `AI_BASE_URL`도 해당 포트로 변경합니다.
Compose 내부 주소는 AI 공개 포트와 관계없이 `http://ai:8000`입니다.

| 상황 | HTTP 상태 | 응답 |
| --- | --- | --- |
| 정상 | 200 | `{"status":"UP"}` |
| 연결 불가 | 503 | `code: AI_UNAVAILABLE` 및 안내 메시지 |
| 연결·읽기 시간 초과 | 504 | `code: AI_TIMEOUT` 및 안내 메시지 |
| AI 오류 또는 잘못된 응답 | 502 | `code: AI_BAD_RESPONSE` 및 안내 메시지 |

오류 응답에 내부 주소·원본 오류 응답·예외 상세를 포함하지 않습니다.
타임아웃은 연결 대기와 각 읽기 대기에 적용되며 전체 요청 시간의 절대 상한은 아닙니다.
애플리케이션 수준의 자동 재시도는 하지 않습니다.

`/actuator/health`는 백엔드와 DB의 상태 확인이며 AI 서버 상태와 분리합니다.
AI를 중지해도 백엔드 자체는 실행할 수 있고, 통신 확인 요청에 오류 응답을 반환합니다.

```bash
docker compose stop ai
docker compose start ai
```

HTTP 통신 테스트는 로컬 임시 HTTP 서버로 정상·오류·지연 응답을 확인합니다.
이 테스트만 실행할 때는 PostgreSQL이나 FastAPI가 필요하지 않습니다.

```bash
./gradlew test --tests '*AiHealthControllerTest'
```

## DB 및 패키지 규칙

Hibernate의 자동 테이블 생성·변경과 SQL 초기화는 사용하지 않습니다.
기능별 패키지는 `auth`, `user`, `diary`, `emotion`, `common`입니다.
각 패키지 안에서 필요한 `controller`, `service`, `repository`, `dto`, `entity`를 추가합니다.

참고: [Spring Boot 데이터 접근](https://docs.spring.io/spring-boot/3.5/how-to/data-access.html)
