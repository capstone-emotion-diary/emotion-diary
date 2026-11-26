# 마스킹 → 대화 → 확정 일기 기억

PC CLI와 headless Android 모두 로컬 마스킹을 확정한 다음 대화 API로 보낸다.
서버는 종료된 세션의 사용자 발언 또는 최신 확정 일기를 E5로 검색하고 대화 모델에
근거로 전달한다. 이름·별칭·복원표는 로컬 SQLite에만 남는다.

## PC 자동 대화

`privmask prepare`와 `scripts.chat talk`는 같은 resolver 생성·검증 옵션을 사용한다.
탐지기는 이름 span을 찾고, E5와 Qwen은 그 span이 누구를 뜻하는지 판단한다.
NER 모델 또는 기존 로컬 탐지 서버는 별도로 준비해야 한다.

```bash
cd ai
python -m scripts.chat --db runtime/phone/local.sqlite3 --scope demo talk \
  --combined --ner-dir models/korean-pii-ner --link-context \
  --link-e5-dir models/multilingual-e5-small-portable --link-e5-file model.onnx \
  --link-model-url http://127.0.0.1:8081/v1 --link-model Qwen3-4B-Q4_K_M
```

`CONVERSATION_SERVER_TOKEN`을 설정한다. 기본 대화 서버는 localhost:8000이며
`--server`로 바꾼다. `--link-model-revision`으로 실행 GGUF 해시를 지정할 수 있다.
resolver는 대화 session_id를 그대로 받아 최근 등장 문맥을 저장한다.
미확정 대상이 남으면 전송하지 않고 기존 확인 파일·finalize·send 경로로 넘긴다.
옵션을 빼면 기존 엄격한 확인 경로를 유지한다.

## Android: 화면 없는 대화 어댑터

`openBackgroundPipeline`으로 연 pipeline을 전달한다. `chat.prepare`는 원문에서 사람·기관·연락처를
기기 안에서 탐지한다. NER, E5, Qwen 가중치는 각각 처음 사용할 때 로드한다. Qwen의 기본
판정 입력은 `input` 형식이다. 판정과 전송 사이에서 필요한 확인을 처리할 수 있다.

```typescript
const chat = openBackgroundConversation(pipeline, {
  scope: signedInLocalScope,
  server: 'https://your-ai-server.example',
  token: conversationAccessToken,
});
const sessionId = await chat.create(createRequestId);
const prepared = await chat.prepare(sessionId, turnRequestId, text);
// plans의 unresolved를 사용자에게 확인받아 confirmations에 담는다.
const answer = await chat.finalizeAndSend(sessionId, turnRequestId, confirmations);
// answer.restored_text를 표시한다.
```

- `create(requestId, style?)`의 `style`은 `guided`·`listening`·`comforting` 중 하나다([대화 방식](conversation-styles.md)). 생략하면 요청에 `style`을 넣지 않고 서버가 guided로 만든다. 같은 생성 ID로 다른 방식을 요청하면 보내기 전에 `request_id_conflict`로 막는다.
- `sessions()`는 재시작 후 로컬 세션·revision·대화 방식(`style`)·미완료 요청 목록을 제공한다.
- `send(sessionId, requestId)`는 저장된 동일 outbox를 재전송한다. 응답 유실이
  발생해도 새 request_id를 발급하거나 자동 재생성하지 않는다.
- `show(sessionId)`는 기기에 저장된 전송 snapshot으로 사용자 원문과 AI 답변을
  복원한다. 미완료 요청은 먼저 `send`로 복구한다.
- `close(sessionId, closeRequestId)`는 종료 요청도 전송 전에 보존한다.
- `send(..., false)`는 그 요청의 과거 기억 사용을 끈다.
- 생성 결과가 불확실하면 `show`의 pending_generation.attempt를 확인한다.
  추가 생성 비용을 사용자가 선택했을 때만 `send(sid, rid, true, attempt)`를
  호출한다. 이 동의는 outbox에 저장하지 않는다.
- `excludeMemory`와 `amendMemory`는 세션 제외·개별 발언 수정/논리 삭제에 연결한다.
- `diaryDraft` → `diaryEdit` → `diaryConfirm`은 기존 일기 API와 연결한다.
  편집문도 pipeline으로 prepare/finalize해야 한다. confirm은 사용자가 실제로
  검토한 source_request_ids를 전달해야 하며 자동 대화 종료에서 호출하지 않는다.

registry_id·세션·outbox·복원 snapshot은 기존 SQLite scope 안의 선택적 conversation
필드에 CAS로 저장한다. 기존 version1 마스킹 DB를 유지하며 모델의 prepare/finalize와
충돌하면 재시도한다. 인증 토큰은 이 상태에 저장하지 않는다. 서버에는
memory_entity_refs의 type/token만 보내며 raw 이름·entity ID·복원표를 보내지 않는다.
이전에 같은 서버로 전송한 동일 entity와 사용자 확인 대상만 과거 기억 복원에 사용한다.

기본 transport는 HTTPS(개발 loopback HTTP 허용), 시간 제한, 응답 크기 확인과
sanitized 오류를 사용한다. Android 네이티브 네트워크 동작·리다이렉트 정책은
기기 검증이 남아 있다. 실제 앱의 인증 및 화면 연결은 별도다.

## 서버 기억 설정

`CONVERSATION_MEMORY_ENABLED=true`와 검증된 E5 폴더를 지정해야 한다.
portable 모델은 `CONVERSATION_MEMORY_E5_FILE=model.onnx`를 사용한다.
기본값은 기존 x86 양자화 파일이며 manifest에 없는 모델은 거절한다.
Bedrock 관리형 프롬프트는 기존 memory_context 변수를 지원하는 번호 버전을 사용한다.
이 작업에서는 배포 설정이나 Bedrock 프롬프트 버전을 변경하지 않았다.

확정 일기의 검색·원본 수정 무효화 정책은 [일기 문서](conversation-diary.md#확정-일기-기억-검색)에 있다.

## 재현 가능한 검증

일반 CI는 Python API·실제 SQLite·Node24 TypeScript 어댑터를 함께 실행한다.
`test_android_conversation.py`가 loopback HTTP 서버를 열어 새 마스킹 → 발언 저장 →
일기 편집·확정 → 종료 → 로컬 DB 재연결 → 새 세션 회상·복원 → 기억 제외·캐시 차단을
검증한다. 여기서 모델 입출력은 fixture이며 모델 정확도·Android 기기 실행을 뜻하지 않는다.
CI Python job에 Node24 설정을 추가하여 이 검증을 건너뛰지 않게 했다.

별도로 실제 모델을 실행할 수 있다. E5와 로컬 LLM 서버를 준비한 뒤:

```bash
cd ai
python -m scripts.evaluate_diary_memory \
  --e5-dir models/multilingual-e5-small-portable --e5-file model.onnx \
  --gguf models/Qwen3-1.7B-Q4_K_M.gguf \
  --model-url http://127.0.0.1:8081/v1 \
  --out runtime/diary-memory-evaluation.json
```

로컬 llama-server 예시(대화 모델 검증용8K 문맥, 기존 모바일4K 설정과 별개):

```bash
llama-server -m models/Qwen3-1.7B-Q4_K_M.gguf --host 127.0.0.1 --port 8081 \
  -t 2 -tb 2 -c 8192 -b 256 -ub 256 -np 1 -ngl 0 \
  --no-warmup --no-cache-prompt --cache-ram 0 --jinja --reasoning off --temp 0
```

이 평가는 합성 이름 span만 지정하고 E5·대상 판정 Qwen·대화 응답 모델은 실제 호출한다.
‘질문 두 개’였던 발언을 ‘세 개’로 편집·확정한 뒤 새 세션에서 수정된 수를 회상하는지
확인한다. 실패 시 자동 확인이나 정답 치환을 하지 않고 결과 JSON에 실패를 남긴다.
Qwen을 대화 응답 모델로 사용한 결과는 Bedrock 품질 평가와 구분한다.

## 클라우드 실제 모델 실행 결과

2026-10-29, x86_64 클라우드 CPU·추론 스레드2개, Qwen3-1.7B Q4와 portable
FP32 E5를 사용했다. 이 회상 검증은 컨테이너 CPU·메모리 제한이 없는 호스트에서
실행했으므로 기존2CPU·4GiB 속도 벤치마크와 직접 비교하지 않는다.
이름 탐지 span은 합성 입력에 직접 지정했다. 모바일 실행이나 Bedrock 호출은 아니다.

- registry 재시작 보존, 확정 일기 단독 source, 확정 entry 검색, 수정 숫자 회상,
  로컬 이름 복원의 다섯 검사를 모두 통과했다.
- 최종 답변: `회사 동료 [PERSON_001]과 발표 연습을 했을 때 질문은 세 개였다.`
- 단계 시간: 첫 발언 마스킹26.69초, 대화32.60초, 편집 마스킹21.30초,
  회상 마스킹20.27초, 검색을 포함한 회상 대화41.53초. 단일 시나리오의 관측값이다.
- 첫 답변에서 입력을 되풀이하는 경향도 관측됐다. 회상 연결 성공을 대화 문체·일반
  사실성 개선으로 해석하지 않는다. 새 모델 품질 개선은 별도다.

재현 입력·마스킹 문장·모델 해시·단계 시간과 실제 결과는
[합성 검증 JSON](../ai/evaluation/diary-memory-smoke-result.json)에 보존했다.
자동 검증은 Python172개 통과(5개 환경별 skip, 기존 xfail1개), Node23개 통과,
Ruff·ESLint·포맷·타입 검사 통과다. 네이티브 코드 변경은 없으며 기기 실행은 남아 있다.
