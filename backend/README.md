# 서비스 서버

- Java 21 / Spring Boot 3.5.16
- Gradle Wrapper 8.14.3 / Groovy
- 기본 패키지: `com.capstone.emotiondiary`

## PostgreSQL 연결

[로컬 DB 실행 안내](../docs/local-db.md)에 따라 PostgreSQL을 실행합니다.
Spring Boot 실행 시 `local` 프로필을 사용하며, 접속 정보는 실행 프로세스의 환경변수에서 읽습니다.

| 환경변수 | 기본값 |
| --- | --- |
| `POSTGRES_HOST` | `127.0.0.1` |
| `POSTGRES_PORT` | `5432` |
| `POSTGRES_DB` | `emotion_diary` |
| `POSTGRES_USER` | `emotion_diary` |
| `POSTGRES_PASSWORD` | 필수 입력 |

Docker Compose가 사용하는 최상위 `.env` 파일을 Spring Boot가 자동으로 읽지는 않습니다.
백엔드를 실행할 터미널 또는 IDE의 실행 설정에도 같은 접속 정보를 지정합니다.
기본값과 다른 DB 이름·계정·포트를 사용했다면 해당 환경변수도 함께 설정합니다.

## 실행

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

## DB 및 패키지 규칙

Hibernate의 자동 테이블 생성·변경과 SQL 초기화는 사용하지 않습니다.
기능별 패키지는 `auth`, `user`, `diary`, `emotion`, `common`입니다.
각 패키지 안에서 필요한 `controller`, `service`, `repository`, `dto`, `entity`를 추가합니다.

참고: [Spring Boot 데이터 접근](https://docs.spring.io/spring-boot/3.5/how-to/data-access.html)
