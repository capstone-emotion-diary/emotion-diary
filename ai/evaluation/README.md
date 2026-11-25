# 실제 대화 평가

MindfulDiary와 후속 연구에서 공개한 사례로 일기 대화를 평가할 때는 [한국어 사용자 입력 20턴](research-diary-v19.json), [출처와 자유 시연 카드](research-diary-v19.md), [V18·V19 대화 및 일기 원문](research-diary-v19-results.md)을 함께 본다.

V20의 질문 예시와 감정 기록 예시는 MindfulDiary 대화 2와 5에서 가져왔다. V19 자료의 케이크 대화 두 편은 같은 사건에서 나왔으므로 V20의 독립 평가에서 제외한다. [별도 소재의 평가 입력](guided-recall-v20.json) · [예시 교체 전후 결과와 대화록](guided-recall-v20-paper-results.md)

한국어 경청의 근거 없는 추측·말끝 반복·첫 글자 시간·완료 시간은 [세 버전 비교와 한국어 연구 근거](korean-listening-comparison-2026-11-22.md) 및 [블라인드 판독용 대화록](korean-listening-transcripts-2026-11-22.md)에 정리했다.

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

## 대화 흐름과 속도 비교

`dialogue-flow-scenarios.json`은 경청에서 조언으로 전환하는 대화, 새 화제, 이전 세션 회상과 정정, 종료를 포함한다. 도자기 대화는 직전 응답이 질문이면 다른 후속 발화를 보낸다. 같은 모델과 E5 설정으로 수정 전후 각각 새 경로에 실행한다. 아래 예시는 Windows에서 프로젝트의 시드니 개발용 추론 프로필과 휴대형 E5 모델을 사용한다.

```powershell
python -m scripts.evaluate_conversation --scenario-file evaluation/dialogue-flow-scenarios.json --output runtime/evaluation/flow-01 --model au.anthropic.claude-sonnet-4-6 --profile capstone --region ap-southeast-2 --e5-dir models/multilingual-e5-small-portable --e5-file model.onnx
```

보고서의 각 턴에서 마스킹된 입력·응답 글자 수(유니코드 코드 포인트), 검색 후보, 실제 응답, Converse 호출 수와 소요 시간을 함께 읽는다. 요약은 완료 턴의 왕복 시간 중앙값·95백분위, 전체 호출과 토큰 사용량을 집계한다. 시간에는 테스트 수송 및 로컬 기록 비용도 포함된다. 자동 검사는 행동·글자 수·금지 문구만 판정한다. 사실과 추측의 구분, 기억의 적절성, 말투와 대화 흐름은 모델에 보내지 않은 각 턴의 `expect`와 실제 대화록을 비교해 판독한다. 장기 문맥은 기존 시나리오와 `--stretch-turns`로 별도 확인한다.

## 스트리밍 버전 비교

같은 평가 스크립트에서 `PYTHONPATH`를 측정할 버전의 `ai` 폴더로 지정한다. 매 실행은 독립 DB, 같은 순서의 마스킹된 입력, 실제 E5와 Bedrock을 사용한다. 첫 글자는 로컬 HTTP 클라이언트가 첫 표시 가능한 답변을 받은 시점, 전체 시간은 저장 후 `done`을 받은 시점이다. 미리보기가 철회되면 `final_first_ms`에는 최종 답변의 첫 표시 시점을 기록한다. 앱 렌더링 시간은 측정 범위 밖이다.

```powershell
$env:PYTHONPATH = (Resolve-Path .).Path
$projectAccountId = Read-Host "테스트할 AWS 계정 번호 12자리"
python scripts/evaluate_conversation_stream.py --profile sky-1043 --account $projectAccountId --region ap-southeast-2 --model au.anthropic.claude-sonnet-4-6 --scenario evaluation/dialogue-flow-scenarios.json --scenario evaluation/dialogue-flow-transfer.json --e5-dir models/multilingual-e5-small-portable --output runtime/evaluation/stream-01
```

비교할 때는 출력 폴더를 매번 새로 지정하고 두 버전의 실행 순서를 교차한다. 실패한 턴도 보고서에 남는다. 실제 입력이 같도록 시나리오의 고정 발화를 사용한다.

경청을 유지하는지와 불확실한 발언을 그대로 받아들이는지도 함께 평가하려면 같은 명령에 `--scenario evaluation/listening-uncertainty.json`을 추가한다. [1043 계정 비교 결과와 판독 기준](listening-comparison-2026-11-22.md)

긴 대화는 위 명령의 시나리오를 `--scenario evaluation/preference-20-turns.json` 또는 `--scenario evaluation/preference-40-turns.json`으로 바꿔 각각 실행한다. 기본 입력 문맥 한도는 20,000자다. `--prompt-budget 3200`으로 낮추면 짧은 합성 발화에서도 이력 발췌가 일어나는지 시험할 수 있다. 각 턴의 `history_turns`는 이전에 완료한 턴 수이고, `retained_turns`는 그중 모델에 사용자·AI 발화 쌍으로 전달된 수다. 오래된 사용자 발화의 발췌 메모는 이 개수에 포함되지 않는다. [답변 내용과 장기 대화 검증 결과](direct-reply-comparison-2026-11-22.md)

## 대화 방식 비교 (guided·listening·comforting)

[대화 방식 설계](../../docs/conversation-styles.md)의 세 방식을 같은 모델·같은 시나리오로 비교한다. [conversation-styles.json](conversation-styles.json)은 막막한 시작, 한 번에 쏟아내기, 속상한 일, 감정 없이 사건만 말하기, 방식과 반대되는 요청, 마무리를 담은 합성 입력이다. 실제 이름·토큰은 쓰지 않는다. **실제 모델 호출 비용이 발생한다.**

직접 모델 호출(`--model`)은 방식만 바꿔 세 번 실행한다. 출력 폴더는 매번 새로 지정한다.

```powershell
foreach ($style in 'guided', 'listening', 'comforting') {
  .\.venv\Scripts\python.exe -m scripts.evaluate_conversation `
    --scenario-file evaluation/conversation-styles.json --style $style `
    --output "runtime/evaluation/styles-$style-01" `
    --model au.anthropic.claude-sonnet-4-6 --profile capstone --region ap-southeast-2 `
    --e5-dir models/multilingual-e5-small-portable --e5-file model.onnx
}
```

관리형 프롬프트는 방식마다 따로 동기화한 release 파일을 `--release`로 준다. 방식이 guided가 아니면 프롬프트 이름이 `-<방식>`으로 끝나야 하고, release 파일의 `style`과 `--style`이 다르면 실행하지 않는다.

```powershell
.\.venv\Scripts\python.exe -m scripts.sync_bedrock_prompt --name diary-dev-listening --style listening --dry-run
```

`report.json`의 `summary.style_metrics`는 관찰 지표다. 자동 검사 실패를 이유로 답변을 고치거나 다시 생성하지 않는다.

| 지표 | 뜻 | 기대 |
| --- | --- | --- |
| `ask_followup_ratio` | 완료 턴 중 질문 턴 비율 | guided > listening > comforting |
| `unrequested_ask_followup` | 사용자가 질문을 청하지 않은 턴(`requests_question`이 아닌 턴)에서 AI가 먼저 물은 수 | comforting 0 |
| `unrequested_question_mark_endings` | 같은 턴 중 답이 물음표로 끝난 수 | comforting 0 |
| `consecutive_ask_followup` | 같은 시나리오에서 두 턴 연속 질문한 수 | listening 0 |

listening은 사용자가 막혔다고 할 때(`stuck_opening`) 질문 하나를 할 수 있으므로 `unrequested_ask_followup`이 0이 아니어도 규칙 위반은 아니다. 감정을 지어내거나 조언했는지는 각 턴의 `expect`와 실제 답변을 사람이 판독한다.
