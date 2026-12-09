# 대화형 일기 앱의 기본 모델로 Claude Sonnet 4.6을 선택한 근거

결정일 · 2026년 11월 30일

**한국어 대화와 일기 초안 생성에는 Amazon Bedrock의 Claude Sonnet 4.6을 사용한다.** 후보 중 Sonnet 4.6은 글쓰기 평가에서 강점을 보였고, 긴 대화에서 지정된 발언을 찾는 평가에서는 Sonnet 4.5를 크게 앞섰다. 기존 앱에서 관리형 프롬프트와 스트리밍을 그대로 사용할 수 있다는 점도 선정에 반영했다.

## 모델별 공개 성능

일기에는 읽기 좋은 문장을 쓰는 능력과 앞서 말한 사실을 정확하게 반영하는 능력이 모두 필요하다. 글쓰기 지표를 먼저 제시하고, 복잡한 추론에서 다른 모델이 어느 정도 앞서는지도 함께 표시했다. Astra와 Sol은 OpenAI GPT-6.2 계열의 서로 다른 모델이다.

| 모델 | 창작 글쓰기 · EQ-Bench v3 Elo ↑ | 추상 추론 · ARC-AGI-2 정답률 ↑ |
|---|---:|---:|
| Claude Sonnet 4.5 | 1,677.1 | 13.6% |
| **Claude Sonnet 4.6** | **1,811.0** | **58.3%** |
| Google Gemini 4 Argon | 1,757.8 | 91.3% |
| Google Gemini 4 Hydrogen | — | 92.5% |
| OpenAI GPT-5.2 | 1,703.0 | 54.2% |
| OpenAI GPT-6.2 Sol | — | 85.8% |
| OpenAI GPT-6.2 Astra | — | 95.8% |

**글쓰기.** EQ-Bench는 같은 창작 과제에 대한 모델의 글을 LLM 심사로 비교한다. Elo는 상대 점수다. 대시(—)는 확인한 v3 공개 표에 해당 모델의 항목이 없다는 뜻이다. 따라서 이 자료로 Sonnet 4.6과 GPT-6.2의 글쓰기 우열까지 정할 수는 없다. [EQ-Bench Creative Writing v3](https://eqbench.com/creative_writing.html) · [평가 방법](https://github.com/EQ-bench/creative-writing-bench)

**추상 추론.** ARC-AGI-2는 예시 격자에서 규칙을 찾아 새 격자에 적용하는 과제다. Sonnet 두 모델과 GPT-5.2는 Anthropic 시스템 카드 표 2.1.A의 수치다. Sonnet 4.6의 58.3%는 본표의 max 설정이며, 각주의 high 결과는 60.42%다. Gemini는 Argon high와 Hydrogen xhigh, GPT-6.2 두 모델은 max에서 ARC Prize가 검증한 수치를 사용했다. 모델별 추론 설정과 연산량이 달라 이 표로 응답 시간이나 호출 비용을 비교할 수는 없다. [Anthropic 시스템 카드](https://assets.claude.com/78073f739564e986ff3e28522761a7a0b4484f84.pdf) · [Gemini Argon](https://arcprize.org/results/google-gemini-4-argon) · [Gemini Hydrogen](https://arcprize.org/results/google-gemini-4-hydrogen) · [GPT-6.2 Astra·Sol](https://arcprize.org/results/openai-gpt-6-2)

## 일기에 필요한 한국어 이해와 대화 문맥

| 공개 평가 | 비교 결과 | 선정에 반영한 점 |
|---|---|---|
| 한국어 독해 · 2026학년도 수능 국어 공통 34문항 | Sonnet 4.6은 지문·문항을 묶어 제시한 일반 모드에서 **34/34문항(76/76점)**. Sonnet 4.5는 문항별 모드에서 **33/34문항(74/76점)** | 두 모델 모두 한국어 지문 이해에 강점을 보인다. 모드가 달라 두 점수 차이를 버전 개선폭으로 해석하지 않았다. |
| 한국어 독해 · 2027학년도 수능 국어 공통 34문항 | Gemini 4 Hydrogen, GPT-6.2 Sol, GPT-6.2 Astra는 같은 일반 모드에서 **모두 34/34문항(76/76점)**. 세 모델 모두 high 설정 | 한국어 독해 기준을 충족할 유력한 대안들이다. 시험 연도가 다른 Sonnet 결과와의 순위 비교에는 사용하지 않았다. |
| 긴 대화에서 지정된 응답 찾기 · OpenAI MRCR v2 | 256K 입력, 유사 요청 8개, 64K 확장 사고 조건의 평균 일치도는 **Sonnet 4.6 90.6%, Sonnet 4.5 10.8%** | 비슷한 사건이나 인물이 반복되는 대화에서 어떤 발언을 가리키는지 구분하는 능력과 관련된다. 짧은 하루치 일기에서 79.8%p 품질 향상을 기대한다는 뜻은 아니다. |

수능 점수는 공개 평가 저장소의 국어 공통 영역만 집계했다. 독해의 정답률과 일기 문체의 자연스러움은 서로 다른 품질 기준이다. [2026 일반 원자료](https://github.com/hehee9/CSAT-benchmark/blob/7da55e4264a1108d3b2ae985065cc1d60c5cb8c2/published/csat-2026/default/results.json) · [2026 문항별 원자료](https://github.com/hehee9/CSAT-benchmark/blob/7da55e4264a1108d3b2ae985065cc1d60c5cb8c2/published/csat-2026/easy/results.json) · [2027 일반 원자료](https://github.com/hehee9/CSAT-benchmark/blob/7da55e4264a1108d3b2ae985065cc1d60c5cb8c2/published/csat-2027/default/results.json) · [MRCR 평가 조건과 결과, 표 2.16.A](https://assets.claude.com/78073f739564e986ff3e28522761a7a0b4484f84.pdf#page=29)

## 프로젝트에서 4.6을 선택한 이유

1. **4.5에서 4.6으로 갈 이유는 글쓰기와 문맥 회수에 있다.** 글쓰기 Elo는 4.6이 133.9점 높고, MRCR에서도 앞선다. 우리 앱은 대화에서 사용자가 정정한 사실, 제외해 달라고 한 내용, 직접 인용한 표현을 구분해 초안에 반영한다. 이 기능에는 앞선 발언을 정확히 다시 찾는 능력이 중요하다. [일기 생성 사양](conversation-diary.md)
2. **Gemini와 GPT-6.2의 추론 우위만으로 일기 품질 향상을 예측하기 어렵다.** Gemini 4 Argon은 ARC-AGI-2에서 4.6을 앞서지만 같은 글쓰기 평가에서는 4.6의 점수가 더 높다. 대안 모델을 재검토할 때는 같은 한국어 대화를 입력하고, 사용자가 말하지 않은 사건·감정의 추가 여부, 정정 반영 여부, 사용자 말투 보존을 가린 평가로 비교한다.
3. **팀의 배포 경로에서 쓸 수 있다.** 시드니 Bedrock에서 Sonnet 4.6의 응답 이력을 확인했다. 11월 30일 같은 프로젝트 관리 계정에서 GPT-6.2 Sol과 Astra는 각각 한 번의 실제 호출에서 모두 `AccessDeniedException`을 반환했다. 이 제한은 해당 계정의 Bedrock 접근 상태다. 앱은 이미 Sonnet 4.6 관리형 프롬프트를 배포하며 서버의 대화 스트리밍도 Bedrock 경로로 구현돼 있다. 별도 API를 연결하면 스트리밍과 프롬프트 캐싱 동작을 다시 검증해야 한다. [모델 설정](../ai/prompts/conversation.bedrock.json) · [프롬프트 배포](bedrock-prompt-sync.md) · [스트리밍 경로](../ai/conversation/api.py)

이번 결정은 대화를 일기로 만드는 기본 모델에 적용한다. 실제 한국어 일기의 원문 충실도, 첫 응답 시간, 일기 한 건당 비용은 위 성능표가 측정하지 않은 항목이므로 앱 평가에서 따로 기록한다.
