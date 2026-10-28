# AWS 프롬프트 수동 관리와 선택적 Git 동기화

## 현재 운영 방식: 수동 수정

2026-10-27 현재 GitHub 연동에 필요한 IAM OIDC 공급자 조회가 조직 SCP의 명시적
거부로 차단되었습니다. `iam:ListOpenIDConnectProviders`와
`iam:GetOpenIDConnectProvider` 모두 거부되어 현재 권한으로 자동 연동을 설정할 수 없습니다.
계정의 고급 기능 전환이나 조직 정책 변경은 수행하지 않았습니다.

당분간 담당자가 AWS 콘솔에서 수정하고 새 버전 ARN을 서버에 적용합니다.
GitHub 워크플로는 AWS 접근 없이 검증만 수행하며, 자동 동기화 작업은
`BEDROCK_PROMPT_AUTO_SYNC_ENABLED` 변수가 정확히 `true`일 때만 실행됩니다.
변수를 등록하지 않거나 `false`로 두면 AWS 동기화는 건너뜁니다.

### 콘솔에서 수정하고 적용하기

1. Amazon Bedrock 콘솔에서 리전을 `ap-southeast-2`로 선택합니다.
2. **프롬프트 관리**에서 `emotion-diary-conversation-dev`(ID: `RBB6OM2EI9`)를 엽니다.
3. 작업 초안(DRAFT)의 `DiaryConversation` 변형에서 시스템 지침을 수정하고 저장합니다.
   모델은 `au.anthropic.claude-sonnet-4-6`을 유지합니다.
4. **버전 생성(Create version)**으로 번호가 붙은 새 버전을 만들고 해당 버전 ARN을 복사합니다.
5. 실행 중인 로컬 서버를 종료하고 아래 명령의 `<새 버전 번호>`를 바꿔 실행합니다.

```powershell
cd C:\emotion-diary\ai
.\scripts\start_bedrock.ps1 -PromptVersionArn 'arn:aws:bedrock:ap-southeast-2:516387401043:prompt/RBB6OM2EI9:<새 버전 번호>'
```

현재 검증된 버전은 `2`입니다. 초안을 저장하거나 새 버전을 생성해도 실행 중인 서버는
자동으로 바뀌지 않습니다. 되돌릴 때는 이전 번호 버전의 ARN으로 다시 실행합니다.
매번 실행 시 새 ARN을 지정하거나 `CONVERSATION_BEDROCK_PROMPT_ARN` 환경변수로
유지해야 합니다. 생략하면 기존 로컬 release 파일에 기록된 버전이 선택될 수 있습니다.

시스템 지침의 `{{allowed_tokens}}`, `{{response_guidance}}`와 첫 사용자 메시지의
`{{first_user_message}}` 변수는 유지합니다. 서버가 이 이름으로 값을 전달합니다.
출력은 `reply`, `action` 필드를 가진 JSON 규약을 유지합니다.
변경한 공통 지침은 Git의 `ai/conversation/prompts.py`에도 반영하여 변경 이력을 남깁니다.
Git과 콘솔의 내용이 다른 상태에서 아래 동기화 명령을 실행하면 Git 내용이 AWS 초안을
덮어쓸 수 있으므로, 수동 운영 중에는 필요 없이 실행하지 않습니다.

## 향후 자동 동기화를 사용할 때

프롬프트의 원본은 `ai/conversation/prompts.py`의 `POLICY`입니다.
모델·최대 출력 토큰·variant 이름은 `ai/prompts/conversation.bedrock.json`에서 관리합니다.
AWS 콘솔에서 이 프롬프트를 직접 수정하면 다음 Git 동기화에서 Git 내용으로 복구됩니다.

## 실행 흐름

1. 기능 브랜치와 PR에서는 AWS 접근 없이 정의·정적 검사·동기화 정책을 검증합니다.
2. `develop`에 반영하면 `emotion-diary-conversation-dev`를 동기화합니다.
3. `main`에 반영하면 별도의 `emotion-diary-conversation-prod`를 동기화합니다.
4. 기존 내용이 달라졌을 때 AWS DRAFT를 갱신하고 변경 불가능한 번호 버전을 발행합니다.
5. 같은 내용의 과거 번호 버전이 있으면 재사용합니다. 설명에는 내용 해시와 Git 커밋을 남깁니다.
6. 발행 결과의 프롬프트 ID·번호·버전 ARN은 GitHub Actions artifact로 보관합니다.

로컬 파일을 저장하는 것만으로는 실행되지 않습니다. 해당 변경을 GitHub의 `develop`이나
`main`에 push하거나 PR을 병합해야 합니다. 수동 실행도 이 두 브랜치에서만 동기화합니다.
개발·운영의 AWS 역할과 프롬프트 ID는 분리합니다.
GitHub Actions의 동시 발행은 브랜치별로 직렬화하고, 콘솔과의 동시 편집은 오류로 중단합니다.

## 최초 준비

현재 로컬 AWS CLI의 `capstone` 프로필로 개발 프롬프트를 만들 수 있습니다.
이 명령은 모델을 호출하거나 사용자 대화를 전송하지 않습니다.
기존에 같은 이름이 있으면 재사용하며 중복 이름은 오류입니다.

```powershell
cd C:\emotion-diary\ai
.\.venv\Scripts\python.exe -m scripts.sync_bedrock_prompt `
  --name emotion-diary-conversation-dev --create `
  --profile capstone --region ap-southeast-2 `
  --output runtime/bedrock/prompt-release-dev.json
```

운영 프롬프트가 필요하면 같은 명령에서 이름과 출력 파일의 `dev`를 `prod`로 바꿉니다.
AWS 변경 없이 설정만 검사하려면 `--create` 대신 `--dry-run`을 사용합니다.

GitHub 저장소 Settings → Secrets and variables → Actions → Variables에 등록합니다.
이 값들은 액세스 키가 아닙니다.

| Repository variable | 값 |
| --- | --- |
| `BEDROCK_PROMPT_AUTO_SYNC_ENABLED` | OIDC 역할과 프롬프트 ID 설정을 마친 뒤 `true`로 활성화 |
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

자동화 재개 전에는 조직 관리자가 프로젝트 정책과 GitHub OIDC 역할 생성 가능 여부를
확인해야 합니다. AWS 공식 문서상 고급 기능 활성화는 계정 업그레이드가 선행되고,
되돌릴 수 없으며 기존 지출 한도가 제거됩니다. 프롬프트 수동 관리에는 필요하지 않습니다.

## 서버에 반영하기

AWS DRAFT 수정과 서비스 적용은 다른 단계입니다. 이 워크플로는 번호 버전 발행까지 수행하며,
서버를 재배포하거나 현재 실행 중인 로컬 서버의 모델 설정을 바꾸지 않습니다.
서버는 `CONVERSATION_BEDROCK_PROMPT_ARN`에 지정된 관리형 프롬프트 번호 버전을 호출합니다.
로컬 실행 스크립트는 이 환경변수가 없으면 개발 release 파일의 `promptVersionArn`을 읽습니다.
서버 배포 시 검증된 artifact의 `promptVersionArn`을 설정에 고정합니다.
되돌릴 때는 이전 artifact의 ARN을 사용하면 됩니다.

관리형 프롬프트는 공통 지침·생성 설정과 변수 자리표시자만 저장합니다.
실제 첫 사용자 발언은 `first_user_message` 변수로, 나머지 대화는 `messages`로 전달합니다.
사용자별 허용 토큰과 출력 재요청 지침은 `allowed_tokens`, `response_guidance` 변수로
전달합니다. 기억을 지원하는 새 템플릿은 `memory_context` 변수도 받습니다.
실제 기록은 이 변수로 매번 전달하며 템플릿에 저장하지 않습니다.
기존 번호 버전에 변수가 자동 추가되는 것은 아닙니다. 첫 사용자 발언은 `messages`에 다시 넣지 않습니다.
프롬프트를 저장해도 입력 토큰은 과금되며 캐싱은 별도 기능입니다.

참고: [UpdatePrompt](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_agent_UpdatePrompt.html),
[CreatePromptVersion](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_agent_CreatePromptVersion.html),
[GitHub OIDC](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws),
[프롬프트 버전 배포](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-management-deploy.html),
[고급 기능 활성화](https://docs.aws.amazon.com/accounts/latest/reference/activate-advanced-features.html).
