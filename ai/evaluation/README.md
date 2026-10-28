# 실제 대화 평가

`conversation-scenarios.json`은 실제 인물이 아닌 합성 입력이다. 기존 평가의 과거 대화8턴×2개와 현재 대화20턴×2개, 동명이인 확인 선택과 사전 판독 기준을 보존한다. API 성공을 대화 내용 합격으로 취급하지 않는다.

이름·기관 탐지만 완료됐다고 가정한다. 기존 MaskingEngine과 전화·이메일 정규식, 사용자 확인, 세션 저장, 실제 E5, 실제 Bedrock, 로컬 복원을 사용한다. FastAPI 구간은 TestClient이며 TCP·모바일·NER 성능 평가는 아니다.

`ai/`에서 실행한다. AWS 로그인 프로필, E5 모델, memory_context를 받는 관리형 프롬프트 release 파일이 필요하다. **실제 모델 호출 비용이 발생한다.** 기존 결과 디렉터리는 덮어쓰지 않는다.

```powershell
.\.venv\Scripts\python.exe -m scripts.evaluate_conversation `
  --output runtime/evaluation/improvements-run-1 `
  --profile capstone --stretch-turns 20
```

`--stretch-turns 20`은 현재 B 대화의 마무리 전에 20개 입력을 추가해40턴을 만든다. 중간 입력은 문맥 부하용 산책 기록이며 마지막 추가 입력은 이전 정정·취소·수량 회상이다. 자연 대화 품질과 반복 부하 구간을 구분해 읽는다.

- `--repeat 2` 등으로 서로 격리된 DB에서 같은 시나리오를 반복한다. 기본1회, 최대5회다.
- `--full-history`는 발췌 문맥 구성을 끈 비교 모드다. 문맥 한도에 도달하면 중단되는 것이 예상된다.
- 출력 JSON에는 실제 마스킹 요청, 모델 출력, memory 후보, 호출 시간·usage가 남는다. 인증 헤더나 AWS 자격 증명은 기록하지 않는다.
- 오류가 나면 자동으로 새 ID나 regenerate_after_attempt로 우회하지 않는다. 결과가 불확실하면 journal과 AWS 호출 기록을 확인하고 재실행 여부를 별도로 결정한다.
- `completed_needs_semantic_review`는 실행 완료일 뿐 의미 평가 합격이 아니다. 기대 조건과 실제 답변을 사람이 판독한다.

고정 스크립트는 모델의 실제 질문에 따라 다음 사용자 입력을 바꾸지 않는다. 실제 사용자 인터뷰·통계적 품질 평가를 대신하지 않는다. `tests/conversation_grounding_cases.json`에는 별도로 사실 추가·미상·취소·과거/현재 구분 사례를 보존한다.
