# AI 서버

Python 3.11 + FastAPI + Uvicorn을 사용합니다.
서버 실행 의존성은 `requirements.txt`, 코드 검사 도구는 `requirements-dev.txt`로 관리합니다.

## Docker로 실행

Docker와 Docker Compose v2를 실행합니다.
저장소 최상위 폴더에 `.env.example`을 복사한 `.env`를 준비하고 `POSTGRES_PASSWORD`를 입력합니다.
Compose는 전체 설정을 읽으므로 AI 서비스만 선택해도 DB 비밀번호 설정이 필요합니다.
복사 명령은 [로컬 DB 실행 안내](../docs/local-db.md)를 참고합니다.

저장소 최상위 폴더에서 실행합니다.

```bash
docker compose up --build -d --wait ai
docker compose ps ai
```

`ai`가 `healthy`이면 브라우저에서 `http://127.0.0.1:8000/health`를 열어 `{"status":"UP"}` 응답을 확인합니다.
API 문서는 `http://127.0.0.1:8000/docs`에서 확인합니다.

- 내 컴퓨터의 접속 포트는 `.env`의 `AI_PORT`로 지정합니다. 기본값은 `8000`입니다.
- 포트는 내 컴퓨터의 루프백 주소에만 공개합니다.
- 같은 Compose 네트워크의 컨테이너에서는 `http://ai:8000`으로 접근합니다.
- 소스나 의존성을 변경하면 위 명령을 다시 실행해 이미지를 빌드합니다.
- `/health`는 FastAPI 서버의 HTTP 응답 상태를 확인합니다.

로그 확인 및 AI 서버만 중지:

```bash
docker compose logs -f ai
docker compose stop ai
```

전체 서비스를 실행하려면 `docker compose up --build -d --wait`를 사용합니다.

## 로컬 Python으로 실행

`ai` 폴더에서 Python 3.11 가상환경을 만든 후 실행합니다.

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m uvicorn main:app --reload
```

## 코드 검사

```bash
ruff check .
ruff format --check .
```

모델 가중치와 학습 데이터는 Git에 올리지 않습니다.
감정 분류용 KoBERT와 RAG 검색용 임베딩 모델은 구분합니다.

참고: [FastAPI Docker 실행 안내](https://fastapi.tiangolo.com/deployment/docker/)
