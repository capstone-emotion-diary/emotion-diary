# 서버의 마스킹 기록을 활용하는 대화

현재 버전은 **종료된 대화의 사용자 발언과 확정 일기**를 AI 서버 DB에서 검색합니다.
확정 일기가 있는 세션은 최신 확정본을 사용하고, 편집 전 발언은 중복 검색하지 않습니다.
[마스킹·대화 통합](conversation-linking-integration.md)에서 Android 연결과 전체 검증 경로를 설명합니다.
실제 이름과 복원 대응표는 클라이언트에 남고, AI 답변을 사용자 사실로 색인하지 않습니다.
새 대화에서도 같은 사용자·로컬 대응표 범위의 같은 토큰은 같은 인물로 연결됩니다.
질의와 과거 기록에 인물이 명시되어 있으면 인물 토큰의 일치를 먼저 확인합니다.
같은 기관 토큰을 공유하는 것만으로 서로 다른 인물을 연결하지 않습니다.
현재 문장에 이름이 없으면 최근 사용자 발언의 인물 토큰으로 검색 범위를 보완합니다.
과거의 이름 생략 발언도 같은 세션의 인물 문맥으로 제한하며, 같은 인물이어도
주제 단어가 겹치지 않는 기록은 제공하지 않습니다. 이는 보수적인 규칙이며 완전한 대명사 해석기가 아닙니다.

## 저장과 검색

- 원본은 기존 서버 `CONVERSATION_DB_PATH`의 SQLite입니다. 클라이언트 DB를 서버가 읽지 않습니다.
- 임베딩은 서버의 실제 multilingual-e5-small ONNX 모델로 계산합니다.
- 벡터 색인은 기본적으로 원본 옆의 `.vectors.sqlite3` 파일에 저장합니다.
- `CONVERSATION_MEMORY_POSTGRES_DSN`을 지정하면 색인에 PostgreSQL pgvector를 사용합니다.
  PostgreSQL로 대화 원본 전체를 이관한 것은 아닙니다.
- 두 색인은 같은 검색 계약을 사용합니다. SQLite는 전수 코사인, PostgreSQL은 정확한
  `<=>` 코사인 거리 검색입니다. ANN 인덱스는 아직 사용하지 않습니다.
- 의미 검색 순위와 한국어 조사 일부를 제거한 단어 일치 순위를 RRF로 결합합니다.
  형태소 분석기나 BM25를 구현한 것으로 설명하지 않습니다.
- 유사도 기본값 `0.84`, 최고 유사도와의 차이 `0.03`, 최대 3개·6,000자 한도는
  초기 실험값입니다. 한국어 마스킹 기록 평가 후 조정해야 합니다.
- 부정·조건이 떨어져 나가지 않게 사용자 발언 전체를 한 조각으로 보존합니다.
  E5 입력 한도를 넘는 발언·질의는 최대512토큰의 모든 창을 임베딩해 가중 평균합니다.
  모델에 전달하는 근거는 원문 전체이며 앞부분만 잘라 저장하지 않습니다.
  최대64개 창과 기억 예산을 넘는 경우는 제한됩니다. 임베딩 구현 ID를 변경해 기존 벡터와 혼용하지 않습니다.
  토큰 창 모드는 대화 검색에서만 명시적으로 켭니다. 기존 /v1/memory 경로의
  기본 E5 동작과 임베딩 계약 ID는 보존하므로 그 경로의 기존 DB를 강제로 초기화하지 않습니다.
- `recorded_at`은 발언 저장 시각입니다. 사건 발생 날짜 추출·기간별 검색은 후속 작업입니다.

## 실행하기

기존 API 의존성과 모델 의존성, E5 파일을 준비합니다.

```powershell
cd C:\emotion-diary\ai
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-privacy.txt
.\.venv\Scripts\python.exe -m scripts.setup_embedding
```

관리형 프롬프트에는 `memory_context` 입력 변수가 있는 **새 번호 버전**이 필요합니다.
기존 개발 버전 2에는 이 변수가 없으며, 기존 실행을 임의로 바꾸지 않습니다.
현재 Git의 템플릿은 `ai/scripts/sync_bedrock_prompt.py`가 생성합니다.
AWS 콘솔에서 공통 정책 `POLICY`, `MEMORY_POLICY`와 아래 데이터 블록을 반영하고
기존 세 입력 변수도 유지한 채 새 버전을 만듭니다.

```text
과거 기록 데이터:
{{memory_context}}
```

사용자별 실제 기록을 AWS 템플릿에 저장하지 않습니다. 데이터는 매 요청의 변수로 전달합니다.
수동 CLI로 Git 정의를 반영하려면 아래를 사용합니다. 기존 AWS 초안을 Git 내용으로
덮어쓰므로 콘솔의 별도 수정이 있다면 먼저 Git에도 반영합니다.

```powershell
.\.venv\Scripts\python.exe -m scripts.sync_bedrock_prompt `
  --name emotion-diary-conversation-dev --prompt-id RBB6OM2EI9 `
  --profile capstone --region ap-southeast-2 `
  --output runtime/bedrock/prompt-release-dev.json
.\scripts\start_bedrock.ps1 -EnableMemory
```

또는 `-PromptVersionArn '새 번호 버전 ARN' -EnableMemory`로 명시합니다.
실행 스크립트는 기억 기능을 켠 경우 해당 버전의 `memory_context` 변수 존재를 확인합니다.
프로필 로그인이 만료됐다면 먼저 CLI 연결을 다시 승인해야 합니다.
GitHub 자동 동기화는 기존처럼 기본 비활성화입니다.

직접 모델 모드에서는 `-DirectModel -EnableMemory`로 관리형 템플릿 없이 같은 기억 정책을
사용할 수 있습니다. 자동으로 직접 호출로 전환하지는 않습니다.

다른 실행 환경에서는 아래 변수를 설정합니다.

| 변수 | 기본값/용도 |
| --- | --- |
| `CONVERSATION_MEMORY_ENABLED` | `false`; 기억 기능을 켤 때 `true` |
| `CONVERSATION_MEMORY_E5_DIR` | 서버에서 읽을 E5 디렉터리 |
| `CONVERSATION_MEMORY_POSTGRES_DSN` | 비우면 서버 SQLite 색인, 지정하면 pgvector |
| `CONVERSATION_MEMORY_MIN_SIMILARITY` | `0.84`; 0~1의 초기 임계값 |
| `CONVERSATION_BEDROCK_PROMPT_MEMORY_CONTEXT` | 새 관리형 ARN을 쓰면서 기억 검색만 끄는 경우 `true`로 지정해 빈 변수를 전달 |

최신 sync 명령의 로컬 release 파일에는 템플릿의 기억 변수 지원 여부도 기록됩니다.
실행 스크립트는 이 파일을 읽으면 기억 검색을 켜지 않아도 필요한 빈 변수를 전달합니다.

Compose의 E5 경로 예시는 `/app/models/multilingual-e5-small`입니다.
모델을 사용하는 이미지는 기존 `PRIVMASK_INSTALL_MODELS=true`로 빌드합니다.
Compose DB 이미지는 PostgreSQL 17에 pgvector 확장이 포함된 이미지를 사용합니다.
DSN에는 실제 DB 사용자·비밀번호를 쓰되 `.env`와 로컬 실행 환경에만 보관합니다.
앱 서버가 외부 DB에 연결할 때는 해당 배포 환경의 인증·TLS 설정을 사용합니다.

## 대화와 로컬 이름 복원

업데이트된 클라이언트가 로컬 대응표별 `registry_id`를 생성하고 재실행 후에도 유지합니다.
서버는 인증으로 정한 scope와 세션의 registry_id로 기록을 제한합니다.
다른 기기에서 새 대응표를 만들면 같은 `[PERSON_001]`이어도 연결되지 않습니다.
기존 세션에는 레지스트리를 추정해 소급 부여하지 않으므로 새 클라이언트로 새 세션을 만듭니다.

턴 요청의 `memory_entity_refs`에는 로컬에서 복원 가능한 토큰 목록만 들어갑니다.
수동 등록된 개체와 이미 같은 서버에 전송했던 동일 entity_id의 토큰을 사용할 수 있습니다.
이름·별칭·라벨·연락처 대응표는 업로드하지 않습니다.
응답 토큰은 서버가 허용한 목록과 요청 시 로컬 대응표 스냅샷을 모두 통과해야 복원됩니다.

응답의 추가 `memory` 필드는 다음을 제공합니다.

- `status`: `disabled`, `no_registry`, `empty`, `paused`, `provided`, `unavailable`.
- `sources`: 모델에 **제공한 후보**의 source ID, 세션·요청 ID, 저장 시각.
  모델이 실제로 인용했거나 문장 전체가 근거에 충실하다는 보장은 아닙니다.

새 프로토콜을 쓰지 않는 기존 클라이언트에는 기억을 제공하지 않으며 기존 응답 필드를 유지합니다.
새 클라이언트의 턴 요청에서 `use_memory=false`로 해당 턴의 검색을 끌 수 있습니다.

```powershell
.\.venv\Scripts\python.exe -m scripts.chat send --session-id SESSION --request-id REQUEST --no-memory
```

같은 source도 현재 질의와 관련되면 여러 턴에 다시 제공할 수 있습니다.
모델 입력에 근거를 다시 주는 것과 사용자에게 같은 기억을 반복해서 말하는 것은 구분합니다.
응답 정책은 불필요한 반복 언급을 억제합니다. 마무리 때는 검색을 보류하고,
사용자 발언의 기억 허용·거절을 인물·주제 범위로 순서대로 적용합니다.
뒤의 재허용과 이번 답변만 제외하는 요청을 구분하며 인용문은 제어 요청에서 제외합니다.
숫자 정정으로 무관한 기억 전체를 영구 중지하지 않습니다. 이는 완전한 언어 이해기가 아닙니다.
관련성이 약하거나 검색 모델·색인에 장애가 있으면 현재 대화만 진행하고 상태를 반환합니다.
서버 원본 DB의 범위·유효성 검사 실패는 검색 장애로 숨기지 않습니다.

## 잘못된 기억 제외

```powershell
.\.venv\Scripts\python.exe -m scripts.chat exclude-memory --session-id PAST_SESSION
```

인증된 `DELETE /v1/conversations/{session_id}/memory`에 해당합니다.
종료된 세션만 제외할 수 있고 재요청해도 같은 제외 상태를 유지합니다.
현재 버전에서는 **세션 전체를 기억에서 제외**하며 대화 원본을 물리 삭제하는 API가 아닙니다.
마스킹을 정정하려면 잘못된 세션을 제외한 뒤 올바른 마스킹으로 새 대화를 저장합니다.

제외 시 대응표 범위의 memory epoch를 증가시키고 파생 벡터를 정리합니다.
색인 장애로 정리가 미뤄져도 원본의 제외 상태를 먼저 적용하여 다시 검색되지 않게 합니다.
이 경우 `index_cleanup_pending`을 반환합니다. 색인 복구 후 같은 제외 요청을 다시 보내면
이미 제외한 원본에서도 정리할 벡터 ID를 찾아 재시도합니다. 제외한 원본을 검색에 다시 포함하지는 않습니다.
영향 범위의 기존 세션은 409 `conversation_memory_changed_start_new_session`으로 중단합니다.
이를 통해 과거 AI 응답·재전송 캐시가 제외된 기억을 다시 사용하지 않게 합니다.
같은 대응표의 다른 진행 중 대화도 새로 시작해야 하는 보수적인 동작입니다.
생성 중 제외됐을 때도 DB 확정 직전에 epoch를 확인하여 응답 저장을 거부합니다.
이미 외부 모델로 전송된 입력을 회수하는 기능은 아닙니다.

## 검증과 현재 범위

### 개별 발언 수정·논리 삭제

`POST /v1/conversations/{session_id}/memory/amendments`에 request_id,
source_request_id, expected_memory_revision과 수정용 마스킹 message를 보낸다.
수정 message는 일반 입력과 동일한 검증을 통과해야 하며 원문 이름을 보내지 않는다.
삭제는 message 대신 `delete: true`를 보낸다. 최초 버전은0이고 수정·삭제마다 증가한다.

종료된 세션의 소유 범위와 출처를 확인하고 동일 요청 ID는 결과를 재사용한다.
수정본에는 새 source ID가 부여된다. 검색·벡터·진행 중 세션은 이전 버전을 사용하지 못한다.
index_cleanup_pending이면 같은 요청으로 이전 벡터 정리를 재시도할 수 있다.
이는 검색용 기억의 수정·논리 삭제이며 원 대화 원본의 물리 삭제는 아니다.
다른 클라이언트가 수정했을 수 있어 로컬 완료 응답 재전송도 서버 epoch 유효성을 확인한다.

```powershell
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
.\.venv\Scripts\python.exe -m pytest -q
```

`TEST_MEMORY_POSTGRES_DSN`이 있으면 실제 pgvector 거리·범위·삭제 통합 검증도 실행합니다.
GitHub의 프롬프트 검증 작업은 pgvector 서비스 컨테이너를 준비합니다.
로컬에서 이 DSN이 없으면 해당 검증만 건너뜁니다.

현재 구현은 기존 단일 토큰 → 단일 서버 scope 인증을 그대로 사용합니다.
다중 사용자 공개 전에는 Java 로그인과 서버 scope 위임을 연결해야 합니다.
앱 화면 통합, 외부 일기 문서의 수집 API, 사건 발생 시점 추출, 기간 검색, 장기 선호·요약,
원본 물리 삭제, 다중 기기 대응표 동기화는 아직 포함하지 않습니다.
서버에는 마스킹된 생활 정보가 남으므로 익명화가 완전히 보장된 것으로 취급하지 않습니다.
