# GitHub에서 Bedrock 대화 프롬프트 발행하기

개발 프롬프트의 원본은 GitHub의 `develop` 브랜치입니다. 대화 정책을 바꾸고 검사를
통과해 병합하면 GitHub Actions가 9101 계정의 시드니 리전 개발 프롬프트
`emotion-diary-conversation-dev` (`8WQNSH9AXF`)에 반영합니다.
개발 브랜치는 전용 IAM 역할과 GitHub OIDC로 인증합니다.
같은 프롬프트가 이미 발행됐다면 기존 번호 버전을 재사용합니다.

프롬프트의 원본은 `ai/conversation/prompts.py`의 `POLICY`입니다.
모델·최대 출력 토큰·variant 이름은 `ai/prompts/conversation.bedrock.json`에서 관리합니다.
AWS 콘솔에서 이 프롬프트를 직접 수정하면 다음 Git 동기화에서 Git 내용으로 복구됩니다.

## 실행 흐름

1. 기능 브랜치와 PR에서는 AWS 접근 없이 정의·정적 검사·동기화 정책을 검증합니다.
2. `develop`에 반영하면 `emotion-diary-conversation-dev`를 동기화합니다.
3. 운영 역할과 변수를 별도로 구성하고 운영 동기화를 켜면 `main`에서 별도의 `emotion-diary-conversation-prod`를 동기화합니다.
4. 기존 내용이 달라졌을 때 AWS DRAFT를 갱신하고 변경 불가능한 번호 버전을 발행합니다.
5. 같은 내용의 과거 번호 버전이 있으면 재사용합니다. 설명에는 내용 해시와 Git 커밋을 남깁니다.
6. 발행 결과의 프롬프트 ID·번호·버전 ARN은 GitHub Actions artifact로 보관합니다.

로컬 파일을 저장하는 것만으로는 실행되지 않습니다. 해당 변경을 GitHub의 `develop`이나
`main`에 push하거나 PR을 병합해야 합니다. 수동 실행도 이 두 브랜치에서만 동기화합니다.
개발·운영의 AWS 역할과 프롬프트 ID는 분리합니다.
GitHub Actions의 동시 발행은 브랜치별로 직렬화하고, 콘솔과의 동시 편집은 오류로 중단합니다.

## 최초 준비

초기 구성 시 9101 계정의 관리 권한으로 개발 프롬프트를 만들 수 있습니다.
이 명령은 모델을 호출하거나 사용자 대화를 전송하지 않습니다.
기존에 같은 이름이 있으면 재사용하며 중복 이름은 오류입니다.

```powershell
cd C:\emotion-diary\ai
.\.venv\Scripts\python.exe -m scripts.sync_bedrock_prompt `
  --name emotion-diary-conversation-dev --create `
  --profile capstone-management-9101 --region ap-southeast-2 `
  --output runtime/bedrock/prompt-release-9101-dev.json
```

운영 프롬프트가 필요하면 같은 명령에서 이름과 출력 파일의 `dev`를 `prod`로 바꿉니다.
AWS 변경 없이 설정만 검사하려면 `--create` 대신 `--dry-run`을 사용합니다.

GitHub 저장소 Settings → Secrets and variables → Actions → Variables에 등록합니다.
이 값들은 액세스 키가 아닙니다.

| Repository variable | 값 |
| --- | --- |
| `BEDROCK_PROMPT_AUTO_SYNC_ENABLED` | OIDC 역할과 프롬프트 ID 설정을 마친 뒤 `true`로 활성화 |
| `BEDROCK_PROMPT_PROD_AUTO_SYNC_ENABLED` | 운영 역할과 운영 프롬프트를 마련한 뒤 별도로 활성화 |
| `BEDROCK_PROMPT_SYNC_ROLE_ARN_DEV` | 개발 프롬프트용 GitHub OIDC 역할 ARN |
| `BEDROCK_PROMPT_SYNC_ROLE_ARN_PROD` | 운영 프롬프트용 GitHub OIDC 역할 ARN |
| `BEDROCK_CONVERSATION_PROMPT_ID_DEV` | 개발 명령 결과의 `promptId` |
| `BEDROCK_CONVERSATION_PROMPT_ID_PROD` | 운영 명령 결과의 `promptId` |

OIDC 역할은 `capstone-emotion-diary/emotion-diary` 저장소의 해당 브랜치만 신뢰하도록
`token.actions.githubusercontent.com:sub`를 제한합니다.
Audience는 `sts.amazonaws.com`을 사용합니다.
각 역할에는 해당 프롬프트와 그 번호 버전에 대한 `bedrock:GetPrompt`,
`bedrock:ListPrompts`, `bedrock:UpdatePrompt`, `bedrock:CreatePromptVersion`만 허용합니다.
CI는 새 프롬프트를 만들거나 다른 프롬프트를 검색하는 권한이 필요하지 않습니다.
모델 호출 권한도 이 동기화 작업에는 필요하지 않습니다.
로컬 `aws login`의 세션이나 장기 액세스 키를 GitHub Secrets에 복사하지 않습니다.

## 서버에 반영하기

AWS DRAFT 수정과 서비스 적용은 다른 단계입니다. 이 워크플로는 번호 버전 발행까지 수행하며,
서버를 재배포하거나 현재 실행 중인 로컬 서버의 모델 설정을 바꾸지 않습니다.
서버는 `CONVERSATION_BEDROCK_PROMPT_ARN`에 지정된 관리형 프롬프트 번호 버전을 호출합니다.
이 PC에서는 성공한 Actions 실행의 `bedrock-prompt-<커밋>` artifact에서 `prompt-release.json`을 내려받아
`ai/runtime/bedrock/prompt-release-9101-dev.json`에 저장하고 `ai/scripts/start_bedrock.ps1`을 실행합니다.
기본 프로필은 `capstone-management-9101`이며 release 파일에서 번호 버전과 기억 변수 지원 여부를 읽습니다.
서버 배포 시 검증된 artifact의 `promptVersionArn`을 설정에 고정합니다.
되돌릴 때는 이전 artifact의 ARN을 사용하면 됩니다.

### 대화 방식별 프롬프트

들어주기·다독이기는 지침이 달라 관리형 프롬프트를 따로 둡니다. 각 방식의 고정 지침을 변경하면 해당 프롬프트의 해시가 바뀝니다.

```powershell
.\.venv\Scripts\python.exe -m scripts.sync_bedrock_prompt --name emotion-diary-conversation-dev-listening --style listening --dry-run
```

- 방식이 `guided`가 아니면 `--name`이 `-<방식>`으로 끝나야 합니다. 기존 프롬프트를 다른 방식의 지침으로 덮어쓰지 않기 위해서입니다.
- 출력 release 파일에 `style`이 기록됩니다. 발행한 ARN은 `CONVERSATION_BEDROCK_PROMPT_ARN_LISTENING`·`CONVERSATION_BEDROCK_PROMPT_ARN_COMFORTING`에 설정합니다.
- 현재 GitHub 워크플로(`bedrock-prompts.yml`)와 `start_bedrock.ps1`은 `guided`만 다룹니다. 방식별 발행·설정을 자동화할지는 별도로 정합니다.

관리형 프롬프트는 공통 지침·생성 설정과 변수 자리표시자만 저장합니다.
실제 첫 사용자 발언은 `first_user_message` 변수로, 나머지 대화는 `messages`로 전달합니다.
사용자별 허용 토큰과 출력 재요청 지침은 `allowed_tokens`, `response_guidance` 변수로
전달합니다. 기억을 지원하는 새 템플릿은 `memory_context` 변수도 받습니다.
실제 기록은 이 변수로 매번 전달하며 템플릿에 저장하지 않습니다.
기존 번호 버전에 변수가 자동 추가되는 것은 아닙니다. 첫 사용자 발언은 `messages`에 다시 넣지 않습니다.

## Sonnet 4.6 프롬프트 캐싱

모델 설정의 `cachePolicyPrefix`가 `true`이면 관리형 CHAT 템플릿은 공통 지침 뒤에 `cachePoint`를 둡니다. 버전 3은 대화 지침, 버전 4는 대화 지침과 과거 기록을 해석하는 공통 규칙까지 포함합니다. 사용자 발언, 과거 일기 발췌, 마스킹 토큰 목록과 요청별 지침은 체크포인트 뒤에서 전달합니다. Sonnet 4.6의 최소 캐시 길이는 1,024토큰이며 이 설정은 기본 유지 시간 5분을 사용합니다. 번호 버전을 발행한 뒤 실행 설정이 그 버전을 가리켜야 적용됩니다. [AWS 프롬프트 캐싱](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html)

### 2026년 11월 30일 시드니 실측

9101 개발 계정에서 `au.anthropic.claude-sonnet-4-6`과 기본 대화 방식(`guided`)을 사용했습니다. 버전 2와 버전 3은 체크포인트를 제외한 프롬프트 내용이 같습니다. 같은 가상 발언 “오늘 발표를 마치고 파란 메모지를 다시 봤어. 후련했어.”를 앱의 Bedrock 호출 함수로 전송했습니다. 두 버전 모두 과거 기록과 허용 토큰 목록은 비웠고 JSON 스키마 출력 모드를 사용했습니다.

| 프롬프트 버전 / 순서 | 호출 | 일반 입력 토큰 | 캐시 쓰기 토큰 | 캐시 읽기 토큰 | 출력 토큰 | AWS 지연(ms) | 호출 함수 전체(ms) |
|---|---|---:|---:|---:|---:|---:|---:|
| 2 / 1 | 일반 | 3,289 | 0 | 0 | 57 | 2,303 | 3,680 |
| 2 / 2 | 일반 | 3,289 | 0 | 0 | 55 | 1,126 | 1,838 |
| 3 / 1 | 일반 | 603 | 2,686 | 0 | 63 | 1,143 | 2,188 |
| 3 / 2 | 일반 | 603 | 0 | 2,686 | 57 | 1,199 | 1,821 |
| 3 / 3 | 일반 | 603 | 0 | 2,686 | 63 | 1,228 | 1,849 |
| 3 / 4 | 스트리밍 | 603 | 0 | 2,686 | 61 | 1,374 | 2,007 |

후속 세 요청 모두 전체 입력 3,289토큰 중 2,686토큰(81.7%)을 캐시에서 읽었습니다. 일반 요청의 두 번째 호출은 버전 2에서 1,838ms, 버전 3에서 1,821ms였습니다. 이 표본에서 확인한 효과는 고정 입력의 재사용입니다. 지연 시간은 요청마다 달랐고, 스트리밍 열의 시간은 응답 완료까지 측정했습니다.

다시 측정할 때는 동일 버전과 출력 모드로 5분 안에 요청을 반복하고 서버의 `bedrock_usage` 로그에서 `cache_write_tokens`, `cache_read_tokens`, `latency_ms`를 확인합니다. 이미 사용 중인 접두사는 첫 측정부터 읽기가 발생할 수 있습니다. 일반 응답은 `usage`, 스트리밍은 마지막 `metadata.usage`에서 같은 항목을 읽습니다. 캐싱 없이 비교할 때는 기존 버전 2를 사용합니다.

참고: [UpdatePrompt](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_agent_UpdatePrompt.html),
[CreatePromptVersion](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_agent_CreatePromptVersion.html),
[GitHub OIDC](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws),
[프롬프트 버전 배포](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-management-deploy.html).

### API 키 직접 호출의 세 페르소나 실측 (2026-12-04)

시드니에서 API 키로 `au.anthropic.claude-sonnet-4-6`을 직접 호출했습니다. 각 방식의 고정 시스템 지침 뒤에 캐시 체크포인트를 두고, 허용 토큰·검색한 기록·턴별 지침과 발화는 그 뒤에 보냅니다.

각 방식에서 빈 대화 이력과 같은 입력 “오늘 발표를 마치고 나니 긴장이 풀렸어.”로 `ConversationResponder.respond`를 연속 두 번 호출했습니다. 관리형 프롬프트 ARN 없이 JSON 스키마 모드로 실행했으며, 여섯 응답 모두 출력 검증을 통과했습니다. 아래 값은 Bedrock Converse 응답의 토큰 수입니다.

| 대화 방식 | 첫 호출 쓰기 | 첫 호출 읽기 | 두 번째 쓰기 | 두 번째 읽기 |
|---|---:|---:|---:|---:|
| 같이 떠올리기 (`guided`) | 2,686 | 0 | 0 | 2,686 |
| 들어주기 (`listening`) | 2,657 | 0 | 0 | 2,657 |
| 다독이기 (`comforting`) | 2,835 | 0 | 0 | 2,835 |

### 앱 대화 경로의 버전 3·4 비교 (2026-11-30)

9101 개발 계정, 시드니 리전, 같은 Sonnet 4.6 AU 프로필과 JSON 스키마로 `ConversationResponder.respond`와 `compose_diary`를 호출했습니다. 위의 호출 함수 단독 측정과 달리 앱이 실제로 만드는 요청별 지침을 포함합니다.

버전 3에서는 이미 AWS에 저장한 페르소나·사실 확인·기억 사용 규칙을 대화 앱이 다시 전송했습니다. 버전 4에서는 배포 파일의 `policyDigest`가 요청할 ARN과 현재 코드의 지침에 일치하면 중복을 생략합니다. ARN, 대화 방식 또는 지침이 달라지거나 배포 파일에 이 값이 없으면 기존 방식으로 보냅니다. 대화 이력, 사용자별 발췌와 출력 검증 실패 시의 수정 요청은 유지합니다. 시작 스크립트가 배포 파일을 읽습니다. 환경 변수로 직접 배포할 때는 같은 파일의 `promptVersionArn`과 `policyDigest`를 각각 `CONVERSATION_BEDROCK_PROMPT_ARN`과 `CONVERSATION_BEDROCK_POLICY_DIGEST`에 지정합니다.

가상 발화는 “［PERSON_001］과 발표를 마치고 가방에서 파란 메모지를 찾았어. 후련했어.”였습니다(실제 토큰은 ASCII 대괄호). 반복 대화는 버전 3 → 4 → 4 → 3 순으로 호출했습니다. 아래는 캐시 쓰기가 0인 요청이며, 시간은 앱의 대화 함수 호출부터 검증된 응답까지입니다.

| 시나리오 | 일반 입력 토큰 (3 → 4) | 캐시 읽기 토큰 (3 → 4) | 앱 응답 시간 (3 → 4) | 확인 결과 |
|---|---:|---:|---:|---|
| 같은 발화 반복 | 3,228 → 98 | 2,686 → 3,212 | 2,015 → 2,031ms | 두 버전 모두 한국어 대화 응답 |
| 다음 턴에서 찾은 물건 묻기 | 3,271 → 141 | 2,686 → 3,212 | 1,610 → 1,625ms | 두 버전 모두 파란 메모지 회상 |
| 두 발화로 일기 초안 작성 | 1,858 → 1,331 | 2,686 → 3,212 | 1,672 → 1,843ms | 두 초안 모두 메모지와 인물 토큰 보존 |

반복 대화에서 총입력은 5,914 → 3,310토큰(44.0% 감소)이었습니다. 초안에는 고유한 작성 지침이 필요해 총입력이 4,544 → 4,543토큰으로 거의 같았습니다. 버전별 4회씩 총 8회 일반 호출이 검증 재요청 없이 끝났습니다. 별도의 버전 4 스트리밍 호출은 마스킹된 과거 발췌를 받아 “파란색 메모지였어요!”라고 답했고, 첫 화면 표시용 조각은 2,000ms, 완료는 2,062ms였습니다. 이 표본으로 지연 시간 개선율이나 청구액 절감률을 추정하기는 어렵습니다.

| 검토한 방법 | 일기 서비스의 상태와 적용 판단 |
|---|---|
| 공통 입력 캐시와 중복 지침 제거 | 기본 대화 방식에 적용하고 실측했습니다. 매번 달라지는 발화와 기억은 공통 구간에서 제외했습니다. [AWS 캐싱 가이드](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html) |
| 응답 스트리밍 | 이미 ConverseStream과 미리보기 검사를 사용합니다. 버전 4에서 첫 조각과 완료를 확인했습니다. [ConverseStream](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ConverseStream.html) |
| 이력 압축과 출력 상한 | 입력 예산 초과 시 최근 턴과 선별한 과거 발췌를 유지합니다. 관리형 출력 상한은 1,024토큰입니다. 짧은 대화와 긴 일기 초안이 이 상한을 공유하므로 이번 단문 표본으로 상한을 낮추지는 않았습니다. [처리량 가이드](https://docs.aws.amazon.com/bedrock/latest/userguide/scaling-throughput-best-practices.html) |
| 완료 요청 재사용과 제한된 재시도 | 이미 동일한 세션·요청 ID와 같은 입력에는 저장된 턴을 재사용합니다. AWS가 생성했는지 불명확한 실패는 재호출하지 않고, 일시적인 생성 전 거절은 제한된 백오프로 처리합니다. [처리량 가이드](https://docs.aws.amazon.com/bedrock/latest/userguide/scaling-throughput-best-practices.html) |
| 캐시 1시간 유지 | 서비스는 5분을 사용합니다. 1시간은 쓰기 단가가 달라서 5~60분 사이 같은 지침을 재사용하는 실제 빈도가 있어야 경제성을 판단할 수 있습니다. [캐시 유지 시간](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html) |
| 배치 추론 | 서비스는 대화·초안 모두 즉시 응답합니다. 대량 오프라인 품질 평가를 별도 수행할 때 적용 대상 모델과 리전을 확인합니다. [Bedrock 처리 방식](https://docs.aws.amazon.com/bedrock/latest/userguide/capacity-limits-cost-optimization.html) |
| 지연 시간 최적화 옵션 | AWS의 `performanceConfig.latency=optimized` 지원 목록에 현재 Sonnet 4.6 AU 프로필이 없어 기본 설정을 유지합니다. [지원 프로필](https://docs.aws.amazon.com/bedrock/latest/userguide/latency-optimized-inference.html) |
