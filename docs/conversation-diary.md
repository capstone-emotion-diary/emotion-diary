# 대화에서 일기 초안·수정·확정 저장

사용자는 하루 동안 있었던 일을 AI와 자유롭게 이야기한다. **일기 생성하기**를 선택하면 `diary-generate`가 현재 세션의 마스킹된 사용자 발언에서 한국어 1인칭 일기 본문을 작성한다. 화면에서는 응답의 `masked_text`를 로컬에서 복원해 보여줄 수 있다. 사용자는 이후 검토하거나 수정한 뒤 저장할 수 있다. 기존 발췌형 초안은 `diary-draft`에서 계속 제공한다.

대화용 응답과 일기 저장을 분리했다. AI의 offer_wrap_up action 자체로 초안을 만들거나 일기를 저장하지 않는다. 명시적인 초안 요청, 수정, 확인 단계를 거친다.

## 입력과 출처

- 현재 세션의 사용자 발언만 원본으로 사용한다. AI 답변과 검색으로 제공한 과거 기억은 초안 원본에서 제외한다.
- source_request_ids를 지정하면 현재 세션의 해당 사용자 발언만 선택한다. 다른 세션의 ID는 거절한다.
- 기본 선택에서 기억 제어 발언과 삭제된 발언을 제외하고 수정한 발언은 최신 마스킹 버전을 사용한다. 발췌 모드는 마무리 발언도 일부 제외한다.
- 생성 시 모델은 나중에 정정한 내용과 시점을 반영하고, 사용자가 밝힌 행동·감정으로 본문을 구성한다. 사용 가능한 사건이 전혀 없다고 모델이 판단하면 `no_diary_material`을 반환한다. 생성 결과에도 마스킹 토큰과 답변 길이 검증을 적용한다. 발췌 모드에서는 선택한 발언이 그대로 이어진다.
- 발췌형 초안은 최대 20,000자다. AI 생성은 매 호출에 모델 입력 한도와 출력 한도(기본 2,000자)를 적용한다. 대화가 한 번에 들어가면 그대로 작성한다. 한도를 넘으면 모델이 마스킹된 원문 조각의 번호를 고르고 서버가 선택된 원문을 시간순으로 모아 일기 생성을 요청한다. 정정·제외·직접 인용을 우선하며, 전체 요청에는 동일한 시간 제한이 적용된다. 긴 대화는 모델 호출이 추가되며 일부 세부가 생략될 수 있다. 확정 전 검토에 쓰는 원래 출처 목록과 수정 버전은 보존한다.

## API

| 메서드·경로 | 동작 |
|---|---|
| POST /v1/conversations/{id}/diary-generate | 일기 생성하기. 아래 초안 생성 요청과 같은 형식으로 AI가 일기 본문을 작성 |
| POST /v1/conversations/{id}/diary-draft | 사용자 발언으로 발췌 초안 생성 |
| GET /v1/conversations/{id}/diary-draft | 현재 초안·확정 상태 조회 |
| PATCH /v1/conversations/{id}/diary-draft | 로컬에서 마스킹한 사용자 수정본 반영 |
| POST /v1/conversations/{id}/diary-draft/confirm | 명시적인 확인 후 masked 일기 저장 |

초안 생성 요청 예시:

```json
{
  "request_id": "draft-create-1",
  "expected_revision": 12,
  "source_request_ids": ["turn-1", "turn-6", "turn-9"]
}
```

응답은 draft_id, draft_revision, source_revision, status, entry_id,
masked_text, allowed_entity_refs, source_request_ids, generation_mode를 포함한다.
초안 단계의 entry_id는 null이며 generation_mode는 AI 생성 시 ai_diary, 발췌 시 user_excerpt다. 요청 재전송에는 동일한 request_id를 사용한다.

수정 요청은 request_id, draft_id, expected_draft_revision, message를 보낸다.
message는 기존 MaskingEngine에서 prepare·확인·finalize한 payload다. 실제 이름·연락처가 있는 편집문을 서버에 바로 보내지 않는다.

확정 요청 예시:

```json
{
  "request_id": "draft-confirm-1",
  "draft_id": "EXAMPLE_DRAFT_ID",
  "expected_draft_revision": 2,
  "confirmed": true,
  "reviewed_source_ids": ["turn-1", "turn-6", "turn-9"]
}
```

confirmed가 true이고 확인한 출처 목록이 일치해야 저장한다. 이는 사용자가 실제로 읽었음을 기술적으로 증명하는 장치가 아니라 클라이언트가 확인 동작을 구분하는 계약이다. 앱에서는 별도의 확인 버튼에 연결해야 한다.

## 버전·재전송·저장

- 초안은 생성 당시 conversation revision을 갖는다. 대화를 더 진행하면 이전 초안은 재검토·재생성이 필요하며 그대로 확정할 수 없다.
- 초안 수정마다 draft_revision을 올린다. 오래된 수정·확정은 충돌로 거절한다.
- request_id와 입력 해시로 동일 요청을 재사용한다. 같은 확정 요청을 재전송해도 일기를 중복 저장하지 않는다.
- diary_drafts는 검토 중 초안, diary_entries는 확인된 마스킹 일기, diary_operations는 작업 재전송 기록이다. 같은 AI 서버 SQLite를 사용한다.
- 로컬 ConversationClient의 diary_generate는 AI 작성을, diary_draft는 발췌를 요청한다. 두 방식 모두 생성·조회·수정·확정 응답에서 같은 토큰 검사를 거치며 로컬 등록 이름을 복원한다. 문서별 bindings는 로컬에 보관한다.
- scope·session과 기억 epoch를 검사한다. 종료된 세션의 일기 관리는 발언 수정 버전을 별도로 검사하여 정정 후 초안을 다시 만들 수 있다. 공개 서비스의 Java 로그인 권한 연결과 앱 편집 화면은 별도다.

## 검증과 남은 기능

사용자 출처만 사용, 초안 단계 미저장, 마스킹 수정, 명시적 확정, 중복 저장 방지,
다른 사용자·세션 거절, 오래된 버전 거절, 미치환 연락처 거절,
실제 API 경로와 로컬 복원을 자동 검증한다. 테스트의 대화 responder는 fixture이며 이 결과를 Bedrock 일기 문체 품질 평가로 주장하지 않는다.

일기 전용 모델 선택, 앱 화면, 일기 날짜·목록 조회·수정·물리 삭제·백엔드 저장소 연결은 후속 구현이다.

## 확정 일기 기억 검색

세션이 종료되고 일기가 명시적으로 확정되어야 다른 세션의 기억 후보가 된다.
이 세션의 최신 확정 일기는 원래 사용자 발언을 대체한다. 선택에서 제외한 발언이나
편집 전 숫자를 함께 검색하여 사용자 수정 내용을 되돌리지 않는다. 초안만 만들었다면
기존 종료 대화 검색을 유지하며 초안 자체는 색인하지 않는다.

기억에는 source_kind=confirmed_diary, entry_id에서 파생한 source_id,
출처 session_id, 저장 시각, 마스킹 문장과 원본 발언 수정 버전이 연결된다.
외부 API memory.sources의 request_id는 이 경우 원본 발언 ID 대신 entry_id다.
사용자·registry 범위와 복원 가능 토큰, 인물·주제·기억 거절 필터를 모두 적용한다.

확정 후 대화를 더 진행해 세션 revision이 바뀌거나 원본 발언 수정·논리 삭제로 출처 버전이 달라지면 해당 확정 일기를 검색에서 제외한다.
이때 이전 확정본이나 원래 발언으로 돌아가지 않는다. 오래된 일기 조회·확정은
stale_diary_revision으로 거절하고 수정된 사용자 발언으로 새 초안을 만든 뒤
다시 확인해야 한다. 전체 세션 기억 제외는 확정 일기에도 적용된다.
종료 후 확정본을 바꾸면 registry의 기억 epoch를 올려 진행 중 대화·캐시도 차단한다.

현재 검색은 최대 세 근거·합계6000자이므로 단일 일기가6000자를 넘으면 검색 결과에
넣지 않는다. 긴 일기의 문맥을 보존하는 검색 발췌는 후속 과제다.
자연스러운 문체 생성과 임의 외부 일기 수집은 이 기능에 포함되지 않는다.
