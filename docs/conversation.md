# 현재 대화 이어가기

현재 세션의 사용자·AI 메시지를 순서대로 저장하고 외부 LLM에 전달합니다. 기본 모드는 현재 세션만 사용합니다. 선택적으로 같은 사용자·대응표 범위의 종료된 대화에서 마스킹된 사용자 발언을 검색할 수 있습니다. 세션 생성·조회·턴 전송·종료 API와 로컬 마스킹 연결 CLI를 제공합니다. 기억 기능은 [서버 기억 안내](conversation-memory.md)를 따릅니다.

대화 모델은 외부 Chat Completions 호환 API 또는 AWS Bedrock Converse를 설정해서 사용합니다. 제공 업체·모델은 자동 선택하지 않습니다. 실제 외부 API의 키가 없는 환경에서는 연결·저장 동작만 확인할 수 있으며, 임시 HTTP 응답 검사를 대화 품질 평가로 설명하지 않습니다.

## 생성 중인 답변 받기

Bedrock을 사용할 때 `POST /v1/conversations/{session_id}/turns/stream`에 기존 턴과 같은 인증 헤더와 마스킹된 JSON 본문을 보냅니다. 응답 형식은 `text/event-stream`입니다. 호출하는 쪽은 HTTP 본문을 도착하는 대로 읽고 빈 줄을 기준으로 SSE 이벤트를 구분합니다. AWS 실행 역할에는 `bedrock:InvokeModelWithResponseStream` 권한이 필요합니다. [AWS ConverseStream](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ConverseStream.html)

| 이벤트 | 수신 측 처리 |
| --- | --- |
| `delta` | `data.text`를 현재 답변 끝에 붙입니다. 조각에는 마스킹된 답변 텍스트가 들어옵니다. 허용된 토큰은 완성된 단위로 전달됩니다. |
| `reset` | 현재 미리보기를 비웁니다. 서버가 검증에 실패한 답변을 한 번 다시 생성합니다. |
| `done` | 표시한 내용을 `data.masked_reply`로 교체합니다. 전체 검증과 저장이 끝났으며 데이터 형식은 기존 턴 응답과 같습니다. |
| `error` | 미리보기를 폐기하고 `data.error`를 처리합니다. `bedrock_outcome_unknown`이면 기존 재생성 동의 절차를 따릅니다. |

예를 들어 `delta("오늘은")`, `delta(" 편하게 이야기해 주세요.")`, `done` 순으로 올 수 있습니다. 생성·전송 경계에 따라 조각 크기는 달라집니다. 연락처와 구분하기 어려운 문자열 등은 검증할 수 있을 때까지 보류합니다. 첫 이벤트가 곧바로 `done`인 경우도 있습니다.

연결이 끊겨도 이미 시작한 생성은 서버에서 마칠 수 있습니다. `done`을 받기 전에 연결이 끊기면 미리보기를 버리고 세션을 조회합니다. 같은 요청 ID와 본문으로 다시 요청하면 저장된 응답은 `done`으로 재전송됩니다. 아직 생성 중이면 `conversation_busy`가 반환될 수 있습니다. 인증·본문 해석 단계의 HTTP 오류와 스트림 안의 `error` 이벤트를 모두 처리해야 합니다.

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

## AWS Bedrock으로 연결

### 이 PC에서 Sonnet 4.6 실행

**동료 PC에서 Bedrock API 키로 실행하기.** `ai/`의 가상환경에 `requirements.txt`를 설치한 뒤 PowerShell에서 아래 명령을 실행합니다. 첫 줄은 입력을 숨기며 키는 현재 터미널의 환경 변수에만 둡니다.

```powershell
$env:AWS_BEARER_TOKEN_BEDROCK = [System.Net.NetworkCredential]::new('', (Read-Host 'Bedrock API 키' -AsSecureString)).Password
.\scripts\start_bedrock.ps1 -CheckAccess
.\scripts\start_bedrock.ps1
```

키 모드의 `-CheckAccess`는 기본 시드니 리전에서 선택한 모델에 짧은 요청을 한 번 보내며 호출 비용이 발생합니다. 시작 시에는 키를 환경에서 읽어 직접 모델을 호출하므로 AWS CLI 로그인이나 프롬프트 release 파일이 필요하지 않습니다. 다른 리전이나 모델을 사용할 때는 두 명령에 같은 `-Region`과 `-ModelId`를 지정합니다. 앱이 PC에 접속할 때 사용하는 `CONVERSATION_SERVER_TOKEN`은 별도입니다. 작업 후에는 `Remove-Item Env:AWS_BEARER_TOKEN_BEDROCK`으로 현재 터미널의 키를 지울 수 있습니다. [AWS API 키 사용법](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys-use.html)

**AWS CLI 프로필로 실행하기.**

`capstone-management-9101` AWS CLI 프로필과 `ap-southeast-2` 리전을 사용하는 실행 스크립트를 제공합니다.
기본 실행은 AWS 관리형 프롬프트의 번호 버전 ARN을 호출합니다.
등록된 프롬프트가 `au.anthropic.claude-sonnet-4-6`을 사용하므로 요청은 시드니에서 시작하며,
호주 추론 프로필에 따라 시드니 또는 멜버른에서 처리될 수 있습니다.
팀원의 프로필 이름은 `-ProfileName`으로 지정합니다. 모델을 자동 변경하지 않습니다.

`aws login` 인증을 읽으려면 Boto3 1.41.0 이상과 AWS Common Runtime이 필요합니다.
이 저장소는 `boto3[crt]`를 버전 고정해 설치합니다. 장기 액세스 키는 만들지 않습니다.

```powershell
cd C:\emotion-diary\ai
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
aws login --profile capstone-management-9101 --region ap-southeast-2
# Actions의 prompt-release.json을 runtime/bedrock/prompt-release-9101-dev.json으로 저장한 뒤 실행
.\scripts\start_bedrock.ps1
```

이미 로그인되어 있다면 `aws login`은 생략합니다. 스크립트는 SDK 인증을 확인한 뒤
`127.0.0.1:8000`에서 한 worker로 서버를 실행합니다. `Ctrl+C`로 중지합니다.
다른 포트는 `-Port 8001`, 인증만 확인할 때는 `-CheckAccess`를 사용합니다.
인증 검사는 실제 모델 응답 성공을 의미하지 않습니다.

GitHub의 `develop` 변경이 검사를 통과하면 9101 계정의 개발 프롬프트에 동기화됩니다.
번호 버전과 적용 절차는 [프롬프트 관리 안내](bedrock-prompt-sync.md)를 따릅니다.
기본 프로필은 `runtime/bedrock/prompt-release-9101-dev.json`에서 버전을 읽습니다.
변경을 적용하려면 원하는 번호 버전 ARN으로 서버를 재시작합니다.
번호 없는 ARN·DRAFT·요청 리전과 다른 ARN은 거부하며 직접 모델로 자동 전환하지 않습니다.

관리형 호출은 `modelId`에 번호 버전 ARN을 지정합니다. 공통 지침·모델·최대 출력 토큰은
AWS 버전의 설정을 사용하므로 요청에 `system`·`inferenceConfig`를 보내지 않습니다.
첫 사용자 발언은 `first_user_message` 변수로 전달하고, 그 이후 assistant/user 이력은
`messages`에 순서대로 붙입니다. 허용 토큰과 재요청 지침은 각각 `allowed_tokens`,
`response_guidance` 변수로 전달합니다. 첫 발언을 이력에 중복 삽입하지 않습니다.
생성된 턴의 `model_id`와 `prompt_version`에는 실제 사용한 버전 ARN을 저장합니다.

직접 모델 호출을 명시적으로 사용할 때는 `.\scripts\start_bedrock.ps1 -DirectModel`을
실행합니다. 이 모드는 기존 코드 지침과 `CONVERSATION_MAX_OUTPUT_TOKENS`를 사용합니다.

Sonnet 실행 스크립트는 `CONVERSATION_BEDROCK_OUTPUT_MODE=json_schema`를 지정해
reply/action 객체를 JSON 스키마로 제한합니다. 개인정보 토큰·질문 수·응답 길이에 대한
기존 검증은 계속 적용합니다. 최초 스키마 컴파일에 최대 약 90초가 걸릴 수 있어
미지정된 시간 예산은 120초로 설정합니다. 직접 호출하는 클라이언트도 이 시간을 고려합니다.
스키마를 지원하지 않는 모델은 `-OutputMode prompt`를 명시합니다. 자동 전환하지 않습니다.

처음 실행하면 서비스 Bearer 토큰을 `ai/runtime/bedrock/server-token.txt`에 생성합니다.
토큰은 AWS 자격증명과 별개이며 출력하거나 Git에 올리지 않습니다.
기존 `CONVERSATION_SERVER_TOKEN`이 있다면 해당 값을 그대로 사용합니다.
다른 터미널에서 기존 대화 CLI를 사용할 때는 같은 토큰을 설정합니다.

```powershell
cd C:\emotion-diary\ai
$env:PYTHONUTF8 = '1'
$env:CONVERSATION_SERVER_TOKEN = (Get-Content -Raw runtime\bedrock\server-token.txt).Trim()
.\.venv\Scripts\python.exe -m scripts.chat create --request-id local_sonnet_001
```

Bedrock 콘솔에서 Anthropic 최초 사용 양식과 적용되는 이용 조건을 확인해야 합니다.
Sonnet 4.6의 모델 접근 상태가 `AVAILABLE`이어야 실제 대화를 호출할 수 있습니다.
`AccessDeniedException`이면 양식 제출·구독 상태와 프로젝트 정책을 확인하고,
모델이나 리전을 자동으로 바꾸지 않습니다. 검증에는 실제 일기가 아닌 합성 문장을 사용합니다.

참고: [Boto3 로그인 인증](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html#login-with-console-credentials),
[Anthropic 모델 접근](https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html),
[호주 Sonnet 4.6 추론 프로필](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html).

### 환경변수를 직접 지정하는 방법

Converse의 system 메시지와 텍스트 대화를 지원하는 모델을 명시적으로 선택합니다.
`CONVERSATION_MODEL_NAME`에는 모델 ID 또는 추론 프로필 ID/ARN을 입력합니다.
모델에 따라 직접 모델 ID 대신 추론 프로필이 필요하며 리전별 지원 여부와 호출 권한을 확인합니다.

로컬 Python에서는 AWS CLI 프로필 또는 SSO 로그인을 준비한 뒤 서버 터미널에서 설정합니다.
다음 예시의 모델 ID는 자리표시자입니다.

```powershell
$env:AWS_PROFILE = 'emotion-diary-dev'
# SSO 프로필일 때 먼저 실행: aws sso login --profile emotion-diary-dev
$env:CONVERSATION_PROVIDER = 'bedrock'
$env:CONVERSATION_BEDROCK_REGION = 'ap-northeast-2'
$env:CONVERSATION_MODEL_NAME = 'YOUR_CONVERSE_MODEL_OR_INFERENCE_PROFILE_ID'
$env:CONVERSATION_SERVER_TOKEN = 'synthetic-service-token-change-me'
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

Bedrock에서는 `CONVERSATION_MODEL_BASE_URL`과 `CONVERSATION_MODEL_API_KEY`가 필요 없습니다.
인증은 Boto3 기본 자격증명 체인을 사용합니다. 로컬 프로필/SSO 또는 임시 자격증명을 사용하고,
EC2 배포에서는 인스턴스 IAM 역할을 사용합니다. `bedrock:InvokeModel` 권한이 필요하며
추론 프로필 사용 시 연결된 모델 리소스에 대한 권한도 확인합니다.
이 서비스의 Bearer 토큰은 AWS 인증과 별개로 CLI와 서버 양쪽에 설정합니다.

Compose는 호스트의 AWS 프로필/SSO 캐시를 자동으로 전달하지 않습니다.
로컬 Compose 확인에는 `.env`에 임시 `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`,
`AWS_SESSION_TOKEN`을 설정할 수 있습니다. EC2 IAM 역할로 실행할 때는 이 값을 비웁니다.
컨테이너에서 역할 자격증명 엔드포인트에 접근할 수 있도록 배포 환경을 구성해야 합니다.
실제 키나 `.env`는 Git에 올리지 않습니다.

Bedrock은 reply/action JSON을 프롬프트로 요청하고 기존 공통 검증을 적용합니다.
`CONVERSATION_OUTPUT_MODE`는 Chat Completions 전용이며 Bedrock에는 전달하지 않습니다.
system 지시·이전 user/assistant·새 사용자 메시지를 Converse 형식으로 전달합니다.
SDK 자동 재시도는 끄고 `conversation/bedrock_retry.py`에서 연결 오류 재시도를 관리합니다.
최초 호출 포함 최대 4회이며, 대기 시간은 `uniform(0, min(8, 1 * 2^n))`초입니다.
기본 설정의 세 번 대기 상한은 1초·2초·4초이며 무작위 지연으로 동시 재요청을 분산합니다.
자동 재시도는 연결을 맺기 전의 실패·연결 시간 초과와 명시적 거부인
ThrottlingException, ModelNotReadyException으로 제한합니다.
읽기 시간 초과·전송 후 연결 중단·서버 5xx·ModelTimeoutException은 재시도하지 않습니다.
그 밖에도 생성 전 거부임을 분류할 수 없는 AWS 오류는 보수적으로 결과 불확실로 처리합니다.
인증·권한·모델 ID·입력 오류는 즉시 실패를 반환합니다.

`CONVERSATION_TIMEOUT_SECONDS`는 Bedrock 한 번의 생성에 대한 재시도 시간 예산입니다.
지연도 이 예산에 포함하고 각 시도의 연결/읽기 타임아웃을 남은 예산에 맞춰 줄입니다.
SDK 인증 조회·DNS·소켓 처리 등에 걸리는 시간까지 강제로 중단하는 엄격한 전체 기한은 아닙니다.
재시도 횟수나 시간 예산을 소진하면 마지막 오류를 기존 공개 코드로 반환합니다.
처리 결과가 불확실하면 HTTP 409 `bedrock_outcome_unknown`과
`automatic_retry=false`, `duplicate_cost_possible=true`를 반환합니다.
외부 생성 전에 conversation_generations 테이블에 요청 ID·마스킹 입력·시도 번호를 저장합니다.
같은 요청의 일반 재전송과 같은 세션의 다른 새 턴은 재호출하지 않고 차단합니다.
미해결 상태는 서버 재시작 후에도 남으며, 응답 생성 뒤 DB 저장에 실패한 경우도 보수적으로 차단합니다.
정상 응답은 턴 저장과 같은 트랜잭션에서 미해결 기록을 삭제합니다.

세션 조회의 `pending_generation`은 없으면 null, 있으면 request_id·attempt·마스킹 message와
`status=unresolved`, `duplicate_cost_possible=true`를 제공합니다.
이는 현재 실행 중이거나 결과가 불확실한 요청이며, 생성 중에는 세션 잠금으로 재생성을 거부합니다.
생성 중 앱 연결이 끊겨도 서버 작업은 계속되며, 완료된 같은 요청을 다시 보내면 저장된 응답을 반환합니다.
조회·일반 재전송은 불확실한 요청을 자동으로 재생성하지 않습니다.

다시 생성하려면 사용자에게 "응답을 받지 못했습니다. 다시 생성하면 추가 비용이 발생할 수 있습니다"를
표시한 뒤 동의를 받아야 합니다. 같은 turns 요청에 조회한 attempt를
`regenerate_after_attempt` 정수로 추가합니다. 메시지와 expected_revision은 원래 값 그대로입니다.
이 값은 한 시도에만 유효하며 새 시도가 불확실하게 끝나도 같은 동의 값으로 다시 호출되지 않습니다.
같은 동의의 재사용은 `stale_regeneration_attempt`이며, 완료된 요청은 동의 여부와 관계없이 캐시를 반환합니다.
다시 동의하려면 최신 attempt를 조회해야 합니다. 재생성 중 연결 전 오류가 나더라도
이전 불확실한 결과가 해소된 것은 아니므로 새로운 명시적 동의를 요구합니다.

Converse에는 외부 과금 중복 방지 보장이 없습니다. 명시적으로 재생성하면 중복 과금될 수 있습니다.
미해결 상태를 지우거나 새 요청 ID를 발급해 자동 재생성하지 않습니다.
한 프로세스·한 worker 전제는 유지되며, 여러 서버 인스턴스 동시 실행은 지원하지 않습니다.

유효한 텍스트의 JSON/토큰 검증 실패에 대한 수정 요청 한 번은 별도의 기존 정책입니다.
수정 생성에도 같은 연결 재시도 정책을 적용하므로 한 턴의 외부 호출 상한은 8회입니다.
잘린 출력·도구 호출·차단 응답은 저장하지 않고 실패 처리합니다.
AWS 오류 본문과 자격증명은 API 응답에 노출하지 않습니다.
권한 거부는 `bedrock_access_denied`, 제한은 `bedrock_throttled`, 잘못된 요청은
`bedrock_invalid_request` 등 고정 오류 코드로 반환합니다. 실패한 턴은 같은 요청 ID로 재전송합니다.

실제 모델 연결 후 정정·감정 변화·질문 거절·종료·재개를 포함한 5~10턴 대화를 확인합니다.

참고: [AWS Converse API](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html),
[Boto3 인증](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html),
[AWS 재시도 권장 사항](https://repost.aws/knowledge-center/bedrock-retry-exponential-backoff-api).

## 설정

| 환경변수 | 의미·기본값 |
|---|---|
| `CONVERSATION_SERVER_TOKEN` | 이 서비스에 접근하는 Bearer 토큰, 16자 이상. 비어 있으면 `PRIVMASK_SERVER_TOKEN` 사용 |
| `CONVERSATION_SERVER_SCOPE` | 서버가 정한 사용자 범위. 비어 있으면 `PRIVMASK_SERVER_SCOPE`, 최종 기본 `demo` |
| `CONVERSATION_DB_PATH` | 기본 `data/conversation/sessions.sqlite3` |
| `CONVERSATION_PROVIDER` | `chat_completions` 기본 또는 `bedrock` |
| `CONVERSATION_BEDROCK_REGION` | Bedrock 리전. 미설정 시 AWS_REGION, AWS_DEFAULT_REGION 순서 |
| `CONVERSATION_BEDROCK_PROMPT_ARN` | 관리형 프롬프트의 번호 버전 ARN. Bedrock 리전과 일치해야 함. 비어 있으면 직접 모델 호출 |
| `CONVERSATION_BEDROCK_PROMPT_ARN_LISTENING` / `CONVERSATION_BEDROCK_PROMPT_ARN_COMFORTING` | 들어주기·다독이기용 관리형 프롬프트 번호 버전 ARN(`sync_bedrock_prompt.py --style`로 발행). 관리형 호출일 때만 쓰며, 비어 있으면 그 방식의 세션 생성을 거절 |
| `CONVERSATION_BEDROCK_OUTPUT_MODE` | 기본 `prompt`. 지원 모델에서 `json_schema`로 reply/action 형식을 제한 |
| `CONVERSATION_MODEL_BASE_URL` | `/chat/completions`를 붙이기 전의 주소 |
| `CONVERSATION_MODEL_NAME` | 업체의 모델 이름 또는 Bedrock 모델/추론 프로필 ID·ARN |
| `CONVERSATION_MODEL_API_KEY` | 외부 모델 인증 키. 서비스 Bearer 토큰과 다름 |
| `CONVERSATION_OUTPUT_MODE` | `json_object` 기본. 그 형식을 지원하지 않는 호환 모델은 `prompt`를 명시 |
| `CONVERSATION_TIMEOUT_SECONDS` | 60초, 최대 120초. Bedrock은 한 생성의 연결 재시도 시간 예산 |
| `CONVERSATION_MAX_OUTPUT_TOKENS` | 기본 1024. 직접 모델 호출에 적용. 관리형 호출은 AWS 프롬프트 버전의 설정 사용 |
| `CONVERSATION_MAX_MESSAGE_CHARS` | 마스킹된 사용자 메시지 2000 코드 포인트 |
| `CONVERSATION_MAX_PROMPT_CHARS` | 이력·시스템 지시를 합쳐 20000 코드 포인트 |
| `CONVERSATION_MAX_REPLY_CHARS` | 2000 코드 포인트 |
| `CONVERSATION_MAX_TURNS` | 세션당 확정 사용자·AI 쌍 기본100개, 최대1000개 |
| `CONVERSATION_CONTEXT_COMPACTION` | 기본true. 문맥 초과 시 최근 대화와 사용자 발췌 메모로 재구성 |
| `CONVERSATION_CONTEXT_RECENT_TURNS` | 최근 원문 유지 목표 기본6턴 |
| `CONVERSATION_CONTEXT_NOTE_CHARS` | 이전 사용자 메모의 최대 길이 기본6000자 |

Chat Completions 외부 모델 연결은 HTTPS와 키가 필요합니다. 숫자 루프백·localhost는 로컬 호환 서버 확인용으로 HTTP·무키 실행을 허용합니다. 프록시와 리다이렉트는 사용하지 않습니다.

어댑터는 `model`, `messages`, `max_tokens`, `stream=false`와 선택적 `response_format={"type":"json_object"}`를 사용합니다. llama.cpp 전용 thinking 옵션을 외부 API에 보내지 않습니다. Native Responses API나 다른 업체의 고유 Messages 형식은 이 어댑터의 대상이 아닙니다. 해당 업체가 위 필드를 지원하는지 확인해야 합니다. 업체 오류를 이유로 형식이나 모델을 자동 변경하지 않습니다.

## API

인증 헤더는 `Authorization: Bearer ...`입니다. 앱 계정은 Spring 발급 접근 토큰의 서명과 발행자·수신자·만료를 FastAPI가 확인한 뒤 `sub`로 격리합니다. CLI 시연은 명시적으로 지정한 서비스 토큰의 기존 범위를 사용합니다. 본문에서 사용자 ID나 임의의 과거 이력을 받지 않습니다. [계정 발급·갱신 및 키 교체](../backend/README.md#앱-계정과-ai-접근)

### 세션 생성

`POST /v1/conversations`

```json
{"request_id":"create_001"}
```

선택 필드 `style`로 대화 방식을 고릅니다: `guided`(기본, 질문으로 함께 떠올리기), `listening`(들어주기), `comforting`(다독이기). 생략하면 `guided`이고 기존과 같게 동작합니다. 방식은 세션 생성 때 한 번 정하며 그 세션의 모든 턴에 쓰입니다. 허용 값이 아니면 422 `invalid_conversation_style`, 같은 `request_id`로 다른 방식을 보내면 409 `request_id_conflict`입니다. 관리형 프롬프트를 쓰는 서버에 그 방식의 ARN이 없으면 503 `conversation_style_not_configured`입니다. [대화 방식 설계](conversation-styles.md)

```json
{"request_id":"create_002","style":"listening"}
```

반환 필드는 `session_id`, `status=active`, `revision=0`입니다(방식을 골라도 같습니다). 세션 조회 응답에는 `style`이 들어갑니다. 같은 생성 ID는 원래 생성 결과를 반환합니다. 최신 상태는 조회 API로 확인합니다. 생성 시 모델을 호출하거나 생성하지 않은 인사를 모델 답변처럼 저장하지 않습니다.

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

allowed_entity_refs는 이번과 앞선 대화에서 실제 허용된 토큰 목록입니다. 기억 기능이 켜진 새 계약에서는 선택된 과거 발언의 복원 가능한 토큰도 포함합니다. 임의 토큰·형식 오류·지원 형식의 원문 연락처는 거부합니다. 현재 범주 밖의 모든 개인정보나 모델이 새로 지어낸 인명을 완전히 탐지하는 기능은 아닙니다.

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

미완료 송신은 원래 요청·revision으로 상태를 확인합니다.
결과 불확실 오류는 show로 pending_generation을 확인하고 사용자가 추가 비용에 동의할 때만:

```powershell
.\.venv\Scripts\python.exe -m scripts.chat show --session-id SESSION_ID
.\.venv\Scripts\python.exe -m scripts.chat send --session-id SESSION_ID --request-id TURN_ID --regenerate-after-attempt 1
```

위의 1은 예시이며 실제 조회한 attempt를 입력합니다. 이 동의는 로컬 outbox에 저장하지 않습니다.
일반 send나 talk에서 동의가 자동 재사용되지 않습니다. 그 요청이 해결되기 전에는 다른 새 턴을 만들지 않습니다. 잘못된 입력을 수정할 때 같은 request_id를 덮어쓰지 않습니다. 취소하려면 세션 종료 또는 새 세션을 사용하고, 서버 응답 수신 여부가 불확실한 요청은 조회 또는 일반 send로 저장 결과를 확인합니다. Bedrock 결과 불확실 상태에서는 별도 동의 없이 생성하지 않습니다.

## PC 발표에서 같은 턴 확인하기

대화 서버를 실행하고 아래 명령은 `ai`에서 실행합니다. Bedrock을 사용할 때는 위의 서버 주소와 서비스 토큰을 같은 터미널에 설정합니다.

```powershell
.\.venv\Scripts\python.exe -m scripts.chat talk --demo --ner-dir models/korean-pii-ner --ner-int8
```

합성 문장을 입력하면 요청 ID와 원문, 확정한 전송 문장, 서버가 응답한 `masked_reply` 순서로 표시합니다. 인물 확인이 필요하면 로컬에서 확인·확정한 뒤 같은 ID로 `chat send --demo --session-id SESSION_ID --request-id REQUEST_ID`를 사용합니다. 오류가 나면 답변 줄은 표시되지 않습니다.

01 대화 화면으로 보여주려면 `:exit`로 터미널 대화를 보존하고, 처음 표시된 세션 ID로 서버 이력을 내려받습니다.

```powershell
.\.venv\Scripts\python.exe -m scripts.chat show --session-id SESSION_ID --out runtime/history.masked.json
```

`app`에서 `npm start -- --web`을 실행합니다. 웹 주소 끝에 `?demo=1`을 붙이고 로그인 후 대화 탭의 **PC 대화 이력 열기**에서 위 JSON을 선택합니다. 각 턴의 전송 문장은 오른쪽, 서버 답변은 왼쪽에 표시됩니다. 브라우저에서 파일을 로컬로 읽으며, 추가 턴은 이력을 다시 내보내 열면 됩니다.

## 직접 대화하기

대화형 CLI도 원문을 먼저 로컬에서 치환합니다. 아래 경로의 NER가 준비돼 있다면:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-privacy.txt
.\.venv\Scripts\python.exe -m scripts.chat talk --ner-dir models/korean-pii-ner --ner-int8
```

기존 세션을 이어가려면 `--session-id SESSION_ID`를 추가합니다. 새 세션의 대화 방식은 `--style listening`처럼 지정합니다(`create` 명령도 같음, 기본 `guided`). 로컬 Qwen 탐지는 NER 옵션 대신 `--detector-url`, `--detector-model`, 선택적 `--strategy`를 사용합니다. 대화 생성용 외부 API 주소와 원문 탐지용 로컬 주소를 혼동하지 않습니다.

- 한 줄씩 입력하면 검증·복원된 답변을 출력합니다.
- `:exit` 또는 Ctrl+C는 세션을 보존하고 나갑니다.
- `:quit`는 서버 세션을 명시적으로 닫습니다.
- 인물 확인이 필요하면 외부 호출 전에 멈추고 로컬 prepared 파일을 안내합니다. 확인 후 finalize하고 같은 ID로 send합니다.
- 원문은 `runtime/chat-local/` 입력 파일에도 보존됩니다. 오류 뒤 새 ID로 중복 대화하지 말고 안내된 요청의 준비·확정·전송 상태를 확인합니다.

다른 마스킹 구현을 연결할 때도 같은 확정 payload와 세션별 토큰 수명 규칙을 유지해야 합니다. 로컬 대응표 초기화·계정 전환 뒤에는 기존 세션을 임의로 이어쓰지 않습니다.

## 프롬프트와 한계

`conversation-ko-v10-day-in-review`에서는 모델이 시간순 대화를 보고 현재 화제와 사용자가 바라는 응답 방식을 판단합니다. 평소에는 사용자가 하루 동안 있었던 일을 편하게 이야기하도록 돕습니다. 글쓰기 방법은 사용자가 물을 때 안내하고, 일기 생성하기 동작에서만 별도 API가 현재 대화를 일기 본문으로 정리합니다. [생성 API](conversation-diary.md) 경청 중 사용자가 문자를 써 달라고 하면 발신자 시점에서 바로 보낼 문구를 작성합니다. 한 번의 부탁이 끝나면 경청을 이어가고, 계속 질문해 달라고 하면 새 요청을 따릅니다. 사용자가 어떤 일을 추측한 것과 실제 확인한 것을 구분합니다. 기간이나 상대의 행동을 말한 경우와 생략한 경우를 나란히 보여 주는 예시로 답변의 세부 수준을 안내합니다. 서버는 모델이 선택한 action을 허용값과 대조해 저장합니다. 관리형 호출에서는 실제 고정된 AWS 번호 버전 ARN도 함께 확인해야 합니다.

모델의 내부 출력은 reply/action JSON이며 사용자에게는 검증된 reply만 보냅니다. action은 respond·ask_followup·offer_wrap_up 중 하나이고 세션 종료나 일기 저장 명령이 아닙니다. 형식·토큰 오류에는 수정 요청 한 번만 허용합니다. 외부 HTTP 오류·사용량 제한을 무한 재시도하거나 고정 답변으로 대체하지 않습니다.

답변 글자 수 상한은 공백을 포함한 마스킹 텍스트에 적용합니다. 질문과 응답의 적절성은 대화 평가에서 확인합니다. API 시간 초과·서버 재시작 시 외부 호출·과금이 정확히 한 번만 일어난다고 보장하지 않습니다.

종료된 세션의 과거 사용자 발언을 검색할 수 있습니다. 현재 대화가 문맥 한도에 가까워지면 최근 대화를 남기고 오래된 사용자 발화를 선별합니다. 모델의 응답 방식(action)이 마지막으로 바뀐 시점의 사용자 발화가 최근 대화에서 빠질 때는 발췌할 공간을 우선 확보합니다. 변화가 없으면 첫 발화를 같은 방식으로 고려합니다. 남은 후보에서는 가장 관련성 높은 발화와 첫 발화를 우선 검토합니다. 남는 공간에는 관련성·정정·최신성 순으로 발화를 담습니다. 각 발췌에는 마스킹된 사용자 원문 전체와 턴 번호, 요청 출처가 들어갑니다. 모델은 발췌와 최근 대화를 함께 읽고 일회성 부탁인지 계속 적용할 선호인지 판단합니다. 우선 발췌도 최근 대화 한 쌍과 함께 담을 공간이 있고 메모 한도를 지킬 수 있을 때 적용합니다. 로컬·서버 SQLite는 암호화하지 않습니다.

## 후속 TODO: 긴 대화의 이력·비용 관리

2026-10-27 사용자 메모: 현재의 전체 세션 이력 전달 방식은 유지하고,
대화가 길어질 때의 입력량·응답 시간·비용 최적화는 후속 개선으로 검토합니다.
아래 항목은 설계 후보이며 구현 완료를 의미하지 않습니다.

2026-10-28 첫 구현에서는 사용자·대응표 격리, 서버 원본 source ID 추적, 세션 단위 기억 제외,
벡터 제거, epoch로 기존 대화·응답 캐시 무효화와 생성 중 제외 검증을 추가했습니다.
세부 동작과 아직 지원하지 않는 정정·삭제 범위는 [서버 기억 안내](conversation-memory.md)를 참고합니다.

- [ ] 최근 대화 원문과 오래된 대화의 요약을 함께 전달하는 방식을 검토합니다.
  유지할 턴 수는 실제 대화 품질과 토큰 사용량을 측정해 결정합니다.
- [ ] 요약에는 사용자 발언의 사실·감정·정정 사항·미해결 질문을 구분해 남기고,
  AI의 추측을 사용자 사실로 저장하지 않도록 설계합니다.
- [ ] 원문 출처와 요약 버전을 추적하고, 마스킹·인물 연결 정정 시 영향받은 요약을
  수정하거나 무효화하는 절차를 마스킹 오류 방어책과 함께 검토합니다.
- [ ] 입력 토큰 예산과 요약 시점을 정하고, 한도 초과 시 사용자에게 안내하는
  동작을 검토합니다. 반복 요약으로 중요한 정보가 소실되는지도 확인합니다.
- [ ] 프롬프트 캐싱과 이력 압축의 효과를 구분해 측정합니다. 캐싱은 반복 처리 비용,
  요약·선별은 입력 길이를 줄이는 수단으로 평가합니다.
- [ ] 같은 합성 대화로 전체 이력 방식과 비교해 정정 반영·인물 토큰 보존·문맥 유지·
  응답 시간·재호출을 포함한 비용을 확인합니다.

## 후속 TODO: 마스킹 오류와 과거 기록 연계의 방어책

2026-10-27 사용자 메모: 마스킹이 잘못되면 과거 기록과 연계한 대화에도 이슈가
생길 수 있으므로 방어책을 검토해야 합니다. 현재는 대화 파트 개발 단계이므로
우선순위는 낮게 두되, 과거 기록 검색·장기 메모리를 대화에 연결하기 전에 검토합니다.
아래 항목은 설계 후보이며 구현 완료를 의미하지 않습니다.

- [ ] 다른 인물을 같은 토큰으로 합치거나 같은 인물을 서로 다른 토큰으로 나누는
  오류, 토큰 재사용·대응표 변경, 개인정보 탐지 누락의 영향을 구분합니다.
- [ ] 인물 연결이 불확실하거나 모순되면 해당 과거 기록의 사용을 보류하고,
  사용자 확인 또는 현재 대화만으로 응답하는 방법을 검토합니다.
- [ ] 기록의 출처·엔터티 식별자·마스킹 정책과 대응표의 버전을 추적해,
  서로 다른 기록을 같은 인물의 사실로 단정하는 것을 방지합니다.
- [ ] 사용자가 마스킹이나 인물 연결을 정정했을 때 영향받은 기록·임베딩·검색 결과·
  요약·캐시를 찾아 제외하거나 재생성하는 절차를 설계합니다.
- [ ] 잘못된 과거 정보가 새 대화와 요약에 반복 저장되어 오류를 확산시키는 경우를
  검토하고, 정정 전 기록의 자동 재사용을 제한하는 방법을 정합니다.
- [ ] 합성 데이터로 인물 오연결, 정정 후 과거 검색, 계정·세션 경계,
  원문 노출 여부를 확인하는 시나리오를 준비합니다.
