# 현재 대화 이어가기

현재 세션의 사용자·AI 메시지를 순서대로 저장하고 외부 LLM에 전달합니다. 관련 없는 다른 세션이나 과거 일기를 검색하지 않습니다. 세션 생성·조회·턴 전송·종료 API와 로컬 마스킹 연결 CLI를 제공합니다.

대화 모델은 외부 Chat Completions 호환 API를 설정해서 사용합니다. 제공 업체·모델은 자동 선택하지 않습니다. 실제 외부 API의 키가 없는 환경에서는 연결·저장 동작만 확인할 수 있으며, 임시 HTTP 응답 검사를 대화 품질 평가로 설명하지 않습니다.

## 시작하기

저장소의 `ai/`에서 실행합니다. 기존 Python 3.11 이상 환경을 사용하거나 가상 환경을 만듭니다.

```powershell
cd C:\emotion-diary\ai
$env:PYTHONUTF8 = '1'
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

아래 값은 자리표시자입니다. 외부 업체의 실제 Chat Completions 호환 주소·모델명·키로 설정한 뒤 호출합니다. 모델 API 키는 채팅·코드·Git에 올리지 않습니다.

```powershell
$env:CONVERSATION_SERVER_TOKEN = 'synthetic-service-token-change-me'
$env:CONVERSATION_MODEL_BASE_URL = 'https://YOUR_PROVIDER/v1'
$env:CONVERSATION_MODEL_NAME = 'YOUR_MODEL'
$env:CONVERSATION_MODEL_API_KEY = 'YOUR_API_KEY'
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

`.env`는 로컬 Python 실행에서 자동으로 읽지 않습니다. 실행 터미널 또는 IDE의 환경변수 기능을 사용합니다. Compose는 저장소 루트 `.env`에서 설정을 전달합니다.
Windows에서는 서버와 CLI를 실행하는 각 터미널에 `PYTHONUTF8=1`을 설정하면 한글·이모지 JSON을 같은 UTF-8로 읽고 쓸 수 있습니다.

서버는 E5·NER·GGUF 가중치 없이 대화할 수 있습니다. 원문 탐지·치환은 별도의 로컬 모듈에서 수행합니다. `/health`는 기존과 같이 `{"status":"UP"}`이며 모델 준비 완료를 의미하지 않습니다.

## 설정

| 환경변수 | 의미·기본값 |
|---|---|
| `CONVERSATION_SERVER_TOKEN` | 이 서비스에 접근하는 Bearer 토큰, 16자 이상. 비어 있으면 `PRIVMASK_SERVER_TOKEN` 사용 |
| `CONVERSATION_SERVER_SCOPE` | 서버가 정한 사용자 범위. 비어 있으면 `PRIVMASK_SERVER_SCOPE`, 최종 기본 `demo` |
| `CONVERSATION_DB_PATH` | 기본 `data/conversation/sessions.sqlite3` |
| `CONVERSATION_MODEL_BASE_URL` | `/chat/completions`를 붙이기 전의 주소 |
| `CONVERSATION_MODEL_NAME` | 업체의 명시적인 모델 이름 |
| `CONVERSATION_MODEL_API_KEY` | 외부 모델 인증 키. 서비스 Bearer 토큰과 다름 |
| `CONVERSATION_OUTPUT_MODE` | `json_object` 기본. 그 형식을 지원하지 않는 호환 모델은 `prompt`를 명시 |
| `CONVERSATION_TIMEOUT_SECONDS` | 모델 호출당 60초, 최대 120초 |
| `CONVERSATION_MAX_OUTPUT_TOKENS` | 1024 |
| `CONVERSATION_MAX_MESSAGE_CHARS` | 마스킹된 사용자 메시지 2000 코드 포인트 |
| `CONVERSATION_MAX_PROMPT_CHARS` | 이력·시스템 지시를 합쳐 20000 코드 포인트 |
| `CONVERSATION_MAX_REPLY_CHARS` | 2000 코드 포인트 |
| `CONVERSATION_MAX_TURNS` | 세션당 확정 사용자·AI 쌍 20개 |

외부 모델 연결은 HTTPS와 키가 필요합니다. 숫자 루프백·localhost는 로컬 호환 서버 확인용으로 HTTP·무키 실행을 허용합니다. 프록시와 리다이렉트는 사용하지 않습니다.

어댑터는 `model`, `messages`, `max_tokens`, `stream=false`와 선택적 `response_format={"type":"json_object"}`를 사용합니다. llama.cpp 전용 thinking 옵션을 외부 API에 보내지 않습니다. Native Responses API나 다른 업체의 고유 Messages 형식은 이 어댑터의 대상이 아닙니다. 해당 업체가 위 필드를 지원하는지 확인해야 합니다. 업체 오류를 이유로 형식이나 모델을 자동 변경하지 않습니다.

## API

인증 헤더는 `Authorization: Bearer ...`입니다. 본문에서 사용자 ID나 임의의 과거 이력을 받지 않습니다. 사용자 범위는 서버 인증 설정으로 결정합니다. 첫 구성은 한 토큰·한 사용자 프로토타입이며 앱 로그인·JWT 연동은 별도입니다.

### 세션 생성

`POST /v1/conversations`

```json
{"request_id":"create_001"}
```

반환 필드는 `session_id`, `status=active`, `revision=0`입니다. 같은 생성 ID는 원래 생성 결과를 반환합니다. 최신 상태는 조회 API로 확인합니다. 생성 시 모델을 호출하거나 생성하지 않은 인사를 모델 답변처럼 저장하지 않습니다.

### 대화 한 턴

`POST /v1/conversations/{session_id}/turns`

```json
{
  "expected_revision": 0,
  "message": {
    "schema_version": "2.0",
    "policy_version": "pii-v4",
    "request_id": "turn_001",
    "masked_text": "오늘 [PERSON_001]와 발표했는데 긴장됐어요.",
    "entity_refs": [{"type":"PERSON","token":"[PERSON_001]"}],
    "active_types": ["PERSON","ORGANIZATION","PHONE","EMAIL"]
  }
}
```

message는 기존 `privmask finalize`의 확정 payload를 그대로 사용합니다. 모델 입력은 현재 세션의 확정된 user/assistant 문장들과 이번 사용자 문장입니다. 앞부분을 조용히 잘라내거나 자동 요약하지 않습니다.

응답 예시는 동작 설명용입니다.

```json
{
  "session_id": "SERVER_SESSION_ID",
  "request_id": "turn_001",
  "revision": 1,
  "masked_reply": "발표하면서 긴장되셨군요. 어떤 순간이 가장 긴장됐나요?",
  "action": "ask_followup",
  "allowed_entity_refs": [{"type":"PERSON","token":"[PERSON_001]"}],
  "response_source": "model"
}
```

allowed_entity_refs는 이번과 앞선 사용자 입력에서 실제 허용된 토큰의 누적 목록입니다. 과거 일기 검색 결과가 아닙니다. 임의 토큰·형식 오류·지원 형식의 원문 연락처는 거부합니다. 현재 범주 밖의 모든 개인정보나 모델이 새로 지어낸 인명을 완전히 탐지하는 기능은 아닙니다.

### 조회와 종료

- `GET /v1/conversations/{session_id}`: 상태·revision과 순서 있는 확정 턴 목록. 내용은 마스킹 상태입니다.
- `POST /v1/conversations/{session_id}/close`: `request_id`, `expected_revision`으로 명시적 종료.

완료된 동일 턴·종료 요청은 저장된 응답으로 재전송을 처리합니다. 같은 ID에 다른 내용은 충돌입니다. 종료 후 새 턴은 거부하지만 이미 완료된 턴의 같은 재전송은 허용합니다.

한 프로세스·한 worker에서 세션별 한 턴만 생성합니다. 생성 중 같은 세션의 새 턴·종료는 409입니다. 모델 호출 동안 SQLite 쓰기 잠금을 유지하지 않고 최종 저장에서 상태·revision을 다시 검사합니다. 생성 실패 시 사용자·AI 한 쌍을 저장하지 않습니다. 여러 worker·분산 실행은 지원 대상으로 두지 않았습니다.

## 로컬 CLI 연결

모든 CLI 명령은 같은 로컬 DB·scope·서버 주소를 사용해야 합니다. 로컬에서도 `CONVERSATION_SERVER_TOKEN` 또는 `PRIVMASK_SERVER_TOKEN`을 설정합니다.

```powershell
$env:CONVERSATION_SERVER_TOKEN = 'synthetic-service-token-change-me'
.\.venv\Scripts\python.exe -m scripts.chat create --request-id create_001 --out runtime/session.json
```

`runtime/session.json`의 session_id를 사용합니다. 사용자 원문은 기존 `privmask prepare` → 필요한 확인 → `finalize`를 거칩니다. 입력·확인 절차는 [마스킹 안내](privacy-masking.md)를 따릅니다.

```powershell
.\.venv\Scripts\python.exe -m scripts.chat send --session-id SESSION_ID --request-id turn_001 --out runtime/reply.local-only.json
.\.venv\Scripts\python.exe -m scripts.chat show --session-id SESSION_ID --out runtime/history.masked.json
.\.venv\Scripts\python.exe -m scripts.chat close --session-id SESSION_ID
```

전역 옵션 `--db`, `--scope`, `--server`는 create/send 등 하위 명령 앞에 둡니다. send는 임의 JSON이 아니라 로컬 DB의 확정 payload를 전송합니다. 반환 JSON의 restored_text는 로컬 복원 결과이며 서버로 전송하지 않습니다.

로컬 DB에 chat_links·chat_outbox를 추가해 실제 송신 요청, revision, 토큰→엔터티 대응 스냅샷을 보관합니다. 앞선 턴에만 등장했던 토큰도 이 이력으로 복원합니다. 서버의 허용 목록이 로컬의 실제 송신 목록과 다르거나 대응표 엔터티가 바뀌면 복원을 거부합니다. 기존 메모리용 restore 형식에 가짜 검색 기록 ID를 넣지 않습니다.

미완료 송신은 원래 요청·revision으로 재시도합니다. 그 요청이 해결되기 전에는 다른 새 턴을 만들지 않습니다. 잘못된 입력을 수정할 때 같은 request_id를 덮어쓰지 않습니다. 취소하려면 세션 종료 또는 새 세션을 사용하고, 서버가 이미 처리했는지 불확실한 요청은 먼저 같은 ID로 재전송해 결과를 확인합니다.

## 직접 대화하기

대화형 CLI도 원문을 먼저 로컬에서 치환합니다. 아래 경로의 NER가 준비돼 있다면:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-privacy.txt
.\.venv\Scripts\python.exe -m scripts.chat talk --ner-dir models/korean-pii-ner --ner-int8
```

기존 세션을 이어가려면 `--session-id SESSION_ID`를 추가합니다. 로컬 Qwen 탐지는 NER 옵션 대신 `--detector-url`, `--detector-model`, 선택적 `--strategy`를 사용합니다. 대화 생성용 외부 API 주소와 원문 탐지용 로컬 주소를 혼동하지 않습니다.

- 한 줄씩 입력하면 검증·복원된 답변을 출력합니다.
- `:exit` 또는 Ctrl+C는 세션을 보존하고 나갑니다.
- `:quit`는 서버 세션을 명시적으로 닫습니다.
- 인물 확인이 필요하면 외부 호출 전에 멈추고 로컬 prepared 파일을 안내합니다. 확인 후 finalize하고 같은 ID로 send합니다.
- 원문은 `runtime/chat-local/` 입력 파일에도 보존됩니다. 오류 뒤 새 ID로 중복 대화하지 말고 안내된 요청의 준비·확정·전송 상태를 확인합니다.

다른 마스킹 구현을 연결할 때도 같은 확정 payload와 세션별 토큰 수명 규칙을 유지해야 합니다. 로컬 대응표 초기화·계정 전환 뒤에는 기존 세션을 임의로 이어쓰지 않습니다.

## 프롬프트와 한계

`conversation/prompts.py`의 `conversation-ko-v1` 정책은 친근한 존댓말, 짧은 응답, 필요한 질문 하나, 정정·거절·마무리 존중을 기본으로 합니다. 감정에 공감하되 상대의 의도나 잘못을 단정하지 않고, 제공되지 않은 과거를 기억한다고 말하지 않도록 지시합니다.

모델의 내부 출력은 reply/action JSON이며 사용자에게는 검증된 reply만 보냅니다. action은 respond·ask_followup·offer_wrap_up 중 하나이고 세션 종료나 일기 저장 명령이 아닙니다. 형식·토큰 오류에는 수정 요청 한 번만 허용합니다. 외부 HTTP 오류·사용량 제한을 무한 재시도하거나 고정 답변으로 대체하지 않습니다.

문자 한도와 질문 부호 검사는 실제 질문의 의미나 모델의 토큰 한도를 완전히 판정하지 않습니다. 제공 업체·모델을 정한 뒤 비용·입력 토큰 한도와 실제 대화의 적절성을 확인해야 합니다. API 시간 초과·서버 재시작 시 외부 호출·과금이 정확히 한 번만 일어난다고 보장하지 않습니다.

장기 RAG·일기 생성·장문 자동 요약·앱 화면은 이번 구현 범위 밖입니다. 로컬·서버 SQLite는 암호화하지 않습니다. 대화용 모델과 API 키를 실제로 설정하기 전에는 외부 모델의 대화 품질을 검증했다고 표현하지 않습니다.
