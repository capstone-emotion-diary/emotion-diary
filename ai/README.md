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

## 개인정보 마스킹과 메모리

- `privmask/`: 로컬 탐지·대응표·동명이인 확인·치환·복원 CLI.
- `privacy_memory/`: 치환 기록의 SQLite 벡터 저장·검색과 실제 모델 응답.
- `POST /v1/memory`: 인증된 치환 요청만 받는 FastAPI 경로.
- `scripts/`: 모델 준비와 실제 모델 HTTP 시연. 고정 응답·정답 비교는 포함하지 않습니다.

기본 `/health`는 기존 생존 확인 계약을 유지합니다. 개인정보 메모리 설정이 없으면
`/v1/memory`는 `503 memory_not_configured`를 반환합니다.
상태 확인 성공이 모델 준비 완료를 의미하지는 않습니다.

실제 E5 또는 NER를 사용하려면 별도 의존성을 설치합니다.

```bash
python -m pip install -r requirements-privacy.txt
python -m scripts.setup_local_model --size 1.7B
python -m scripts.setup_embedding
python -m scripts.setup_ner
python -m scripts.run_demo --semantic --ner-dir models/korean-pii-ner --ner-int8
```

엔진 다운로드는 Windows x64 기준입니다. 다른 환경은 모델 다운로드의
`--model-only` 옵션과 플랫폼별 llama.cpp 빌드를 사용합니다.
가중치·실행 엔진·원문·대응표·실행 결과는 Git에 올리지 않습니다.

시연은 실제 모델을 사용하지만 동명이인 선택은 시나리오의 확인 JSON입니다.
탐지 정답을 알고 자동 보정하는 기능이나 정확도 평가는 포함하지 않습니다.
명령별 실행과 Docker의 모델 설정은 [개인정보 마스킹 안내](../docs/privacy-masking.md)를 따릅니다.

참고: [FastAPI Docker 실행 안내](https://fastapi.tiangolo.com/deployment/docker/)

## 현재 대화 이어가기

종료된 마스킹 대화를 다음 대화에서 참고하는 첫 구현은
[서버 기억 안내](../docs/conversation-memory.md)를 따릅니다.
서버 SQLite 또는 PostgreSQL pgvector 색인과 실제 E5 모델을 사용하며 기억 기능의 기본값은 비활성화입니다.
기억 기능을 켜면 SQLite 캐시는 기본적으로 이진 형식을 사용합니다. 기존 JSON 캐시의
오프라인 변환과 JSON 복귀 설정은 [이진 캐시 안내](../docs/binary-cache.md)를 따릅니다.
일기 확정·세션 종료·기억 수정 시 벡터를 미리 생성하며, 실패한 누락 벡터는 검색 시 보충합니다.

`conversation/`은 현재 세션의 사용자·AI 이력을 순서대로 전달하는 별도 대화 서비스입니다.
세션 생성·조회·턴 전송·종료, 요청 재전송과 revision 검사를 제공합니다.
외부 Chat Completions 호환 API 또는 AWS Bedrock Converse를 환경변수로 선택합니다.
Bedrock은 모델/추론 프로필 ID·리전과 AWS SDK 인증을 사용합니다.
이 PC에서 Sonnet 4.6을 실행하려면 `ai` 폴더의 `.\scripts\start_bedrock.ps1`을 사용합니다.
기본 설정은 `capstone` 프로필·`ap-southeast-2` 리전이며, 로컬 release 파일에 기록된
AWS 관리형 프롬프트의 번호 버전을 호출합니다. 직접 모델 호출은 `-DirectModel`로 선택합니다.
현재 프롬프트는 AWS 콘솔에서 수동 수정하며, 새 버전을 적용할 때는
`-PromptVersionArn`으로 새 번호 버전 ARN을 지정합니다.
자세한 절차는 [프롬프트 관리 안내](../docs/bedrock-prompt-sync.md)를 참고합니다.
E5·NER를 서버의 필수 의존성으로 추가하지 않습니다.

`python -m scripts.chat`은 기존 마스킹 확정 요청 전송과 세션별 응답 복원을 지원합니다.
`talk`는 입력을 로컬 모델로 먼저 치환하고 대화하며, 인물 확인이 필요하면 전송 전에 멈춥니다.
현재 세션을 넘어선 RAG와 일기 생성은 아직 연결하지 않았습니다.

설정·실행·마스킹 담당자와의 접점은 [대화 실행 안내](../docs/conversation.md)를 따릅니다.

비교용으로 마스킹 없이 로컬 LLM이 대화와 일기 생성을 모두 맡는 `python -m local_only`가 있습니다.
준비·실행은 [로컬 전용 모드 안내](../docs/local-only.md)를 따릅니다.
