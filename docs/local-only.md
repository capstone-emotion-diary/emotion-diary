# 로컬 전용 모드 (비교용)

마스킹 없이 이 기기의 로컬 LLM이 대화 답변과 일기 생성을 모두 맡는 모드입니다. 팀 방식(로컬 마스킹 → 외부 LLM → 복원)과 실행 시간·품질을 비교하기 위해 만들었습니다.

| | 로컬 전용 모드 | 팀 방식(마스킹 + 외부 LLM) |
| --- | --- | --- |
| 원문이 나가는 곳 | 없음(loopback 모델 서버만) | 없음(마스킹된 글만 외부로) |
| 대화·일기 모델 | 로컬 GGUF 모델(기본 Qwen3-4B Q4_K_M) | Bedrock 등 외부 모델 |
| 대화 정책·일기 작성 규칙 | 같은 코드(`conversation.responder`) | 같은 코드 |

## 구조

- `ai/local_only/responder.py`: `ConversationResponder`를 물려받아 모델 호출(`_generate`)만 바꿉니다. 프롬프트 구성, 긴 이력 정리, 글자 수 제한, 일기 작성 지침, 형식 오류 시 한 번 재요청은 외부 모드 코드를 그대로 씁니다. 그래서 두 모드의 차이는 모델과 마스킹 여부뿐입니다.
- 모델 주소는 `127.0.0.1`·`localhost`만 허용합니다(`detector_must_be_local`). 원문이 실수로라도 기기 밖으로 나가지 않게 합니다.
- 원문을 그대로 다루므로 외부 모드의 마스킹 토큰 허용 목록 검사와 연락처 거절 검사는 하지 않습니다. `reply`·`action` JSON 형식 검사는 같습니다.
- Qwen3의 생각(thinking) 출력은 기본으로 끕니다(`chat_template_kwargs.enable_thinking=false`). 켜 두면 답 전에 긴 추론을 써서 속도 비교가 왜곡됩니다. 그래도 앞에 `<think>` 블록이 붙으면 떼고 읽습니다.
- `ai/local_only/session.py`: 세션 하나를 JSON 파일 하나로 저장합니다(기본 `ai/runtime/local_only/session.json`, Git 제외 경로). 원문 대화·일기와 호출별 측정값(전체 시간, 프롬프트 처리·생성 시간, 초당 생성 토큰, 재요청 횟수)이 들어갑니다. 이 파일은 커밋하지 않습니다.
- 일기 재료는 외부 모드와 같이 사용자 발언만 시간순으로 씁니다. 일기를 만든 세션에는 대화를 더 보낼 수 없습니다(`conversation_closed`).

## 준비

`ai/`에서 실행합니다. 공식 llama.cpp 배포판(`b11879`, Windows CPU)과 공식 `Qwen/Qwen3-4B-GGUF`의 `Qwen3-4B-Q4_K_M.gguf`(약 2.5GB)를 고정 revision·SHA-256으로 받습니다. 받은 파일은 `ai/vendor/`, `ai/models/`에 두고 커밋하지 않습니다.

```powershell
cd ai
$env:PYTHONUTF8 = '1'
.\.venv\Scripts\python.exe -m scripts.setup_local_chat_model --model qwen3-4b
```

## 실행

터미널 1: 모델 서버를 loopback에만 띄웁니다. `--jinja`는 생각 모드 끄기에 필요합니다.

```powershell
.\vendor\llama.cpp\b11879\llama-server.exe -m .\models\Qwen3-4B-Q4_K_M.gguf --host 127.0.0.1 --port 8082 -c 16384 --jinja
```

터미널 2: 대화합니다. `/일기`로 일기를 만들고 `/끝`으로 나갑니다. 답변 뒤에 action과 걸린 시간이 표시됩니다.

```powershell
$env:PYTHONUTF8 = '1'
.\.venv\Scripts\python.exe -m local_only chat --session runtime\local_only\session.json
.\.venv\Scripts\python.exe -m local_only diary --session runtime\local_only\session.json
.\.venv\Scripts\python.exe -m local_only stats --session runtime\local_only\session.json
```

- `stats`는 측정값 요약만 출력하고 대화 내용은 출력하지 않습니다.
- 오류는 코드만 출력합니다(원문·답변을 남기지 않음).
- 다른 주소·모델 이름은 `--base-url`·`--model` 또는 `LOCAL_ONLY_MODEL_BASE_URL`·`LOCAL_ONLY_MODEL_NAME`으로 지정합니다. 시간 제한은 `LOCAL_ONLY_TIMEOUT_SECONDS`(기본 300초), 생각 모드 끄기는 `LOCAL_ONLY_DISABLE_THINKING`(`true`/`false`)입니다.

## 측정 해석 시 주의

- 노트북 측정값입니다. 같은 모델이라도 휴대폰에서는 보통 더 느리고 메모리 제약으로 큰 모델을 올리지 못합니다. 노트북 결과는 로컬 전용 모드에 유리한 조건입니다.
- 프롬프트 글자 수 상한(20000자)은 외부 모드와 같습니다. 모델 서버의 문맥 길이(`-c`)가 부족하면 긴 대화에서 서버 오류가 날 수 있습니다.
- 비교 입력은 합성 대화만 씁니다. 실제 일기는 쓰지 않습니다.

## 구현되지 않은 것

- 과거 일기 검색(기억) 연결. 현재는 한 세션 안의 대화만 씁니다.
- 마스킹 모드와 같은 명령으로 바꿔 쓰는 `--mode` 토글과 두 모드 비교 스크립트.
- Gemma·Kanana 모델 준비(현재 `qwen3-4b`만).
- 스트리밍 답변, 휴대폰 실행.
