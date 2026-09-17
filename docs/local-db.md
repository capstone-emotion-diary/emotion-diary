# 로컬 PostgreSQL 실행

Docker와 Docker Compose v2를 사용합니다. Windows와 macOS에서는 Docker Desktop을 실행합니다.
아래 명령은 저장소 최상위 폴더에서 실행합니다.

## 환경변수

`.env.example`을 `.env`로 복사합니다.

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Linux/macOS:

```bash
cp .env.example .env
```

`.env`의 `POSTGRES_PASSWORD`에 로컬 개발용 비밀번호를 입력합니다.
`.env`는 Git에 올리지 않습니다. 비밀번호에 `$` 또는 `#`이 있으면 값을 작은따옴표로 감쌉니다.

| 변수 | 용도 | 기본값 |
| --- | --- | --- |
| `POSTGRES_DB` | 데이터베이스 이름 | `emotion_diary` |
| `POSTGRES_USER` | 로컬 DB 관리 사용자 | `emotion_diary` |
| `POSTGRES_PASSWORD` | 로컬 DB 비밀번호 | 직접 입력 |
| `POSTGRES_PORT` | 내 컴퓨터에서 접속할 포트 | `5432` |

## 실행 및 확인

```bash
docker compose up -d --wait db
docker compose ps
```

`db`가 `healthy`로 표시되면 접속할 수 있습니다. 로그는 `docker compose logs db`로 확인합니다.

기본 설정으로 SQL 실행:

```bash
docker compose exec db psql -U emotion_diary -d emotion_diary -c "SELECT current_database(), version();"
```

사용자나 DB 이름을 변경했다면 `-U`와 `-d` 뒤의 값도 변경합니다.

DB 도구에서 접속할 때는 호스트 `127.0.0.1`, 포트 `5432`와 `.env`의 DB 이름·사용자·비밀번호를 입력합니다.
이미 5432 포트를 사용 중이면 `POSTGRES_PORT`를 5433 등으로 변경하고 그 포트로 접속합니다.
포트는 내 컴퓨터의 루프백 주소에만 연결합니다.

## 종료 및 데이터 보관

```bash
docker compose down
```

데이터는 Docker의 `postgres_data` 볼륨에 보관하므로 위 명령으로 컨테이너를 종료해도 유지됩니다.
`docker compose down -v` 또는 볼륨 삭제는 저장된 DB 데이터도 삭제합니다.

DB 이름·사용자·비밀번호 환경변수는 빈 데이터 볼륨을 처음 초기화할 때 적용됩니다.
기존 DB가 있으면 `.env`만 바꾸어도 DB 계정이나 비밀번호가 변경되지는 않습니다.

참고: [PostgreSQL 공식 Docker 이미지](https://hub.docker.com/_/postgres)
