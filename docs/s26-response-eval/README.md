# S26 응답 시간·품질 비교: 로컬 LLM 단독 vs 우리 서비스

4차 피드백의 "로컬 LLM만 사용하는 방식과 본 서비스를 비교하는 지표"를 위한 예비 평가.
같은 갤럭시 S26에서, 같은 가상 대화 3개(`scenarios.json`, 시나리오당 사용자 발화 4개)를 두 구성에 똑같이 넣는다.

> 교수님께 제안한 **응답 시간 본 측정(입력 5개 × 5회 × 2구성 = 50회)** 의 입력·규칙·순서는 [`timing-protocol.md`](timing-protocol.md)에 있다.
> 아래 4턴 대화 시나리오는 보조 측정(턴이 쌓일 때의 시간 변화, 맥락 유지)용이다.

| 구성 | 무엇이 도는가 | 측정 방법 |
|---|---|---|
| 로컬 LLM 단독 | 기기 안 Gemma 4 E2B(LiteRT-LM, GPU 요청)만. 원문 그대로, 마스킹·서버·외부 LLM 없음 | 기준선 APK가 발화마다 시간·답변을 JSON으로 저장 |
| 우리 서비스 | 앱의 마스킹·일반화 → 서버 → 외부 LLM → 복원 | 앱 화면 녹화로 시간 측정, 답변 복사 |

두 구성의 응답 시간 기준은 **사용자 발화 전송 → 답변 전체 표시**로 같다.
로컬 모델의 첫 로드(콜드 스타트)는 `initializeMs`로 따로 기록하고 응답 시간에서 뺀다.

## 1. 로컬 LLM 단독 (기준선 APK)

`app/tests/device/chat-baseline/`은 팀의 기존 `app/tests/device/gemma` 벤치마크와 같은 모델·런타임·다운로드 검증을 쓰고,
동일인 판정 대신 대화 응답만 측정하도록 바꾼 것이다. 시스템 지침은 서비스와 같은
`ai/conversation/prompts.py`의 `같이 떠올리기(guided)` 지침에서 JSON·마스킹 토큰 형식 문장만 뺀 것이다.

저장소 루트에서:

```sh
python app/tests/device/chat-baseline/prepare.py          # 시나리오·지침을 APK 자산으로 생성
gradle -p app/tests/device/chat-baseline assembleDebug    # gemma 벤치와 같은 도구(SDK 36, Gradle 9.3.1, JDK 25)
```

Gradle 도구가 없으면 Android Studio에서 `app/tests/device/chat-baseline` 폴더를 열고 **Build → Build APK(s)** 로 만든다.
gemma 벤치마크를 빌드해 본 팀원이 있다면 같은 환경에서 위 명령만 실행하면 된다.

S26 원격 실행환경에서 adb 연결이 된 상태로(`adb devices`에 S26이 보이면 됨):

```sh
adb -s SERIAL install -r -t app/tests/device/chat-baseline/build/outputs/apk/debug/S26ChatBaseline-debug.apk
adb -s SERIAL shell am start -S -n org.emotiondiary.chatbaseline/.ChatActivity --ei repeats 3
```

- 화면 잠금을 풀고 앱을 **앞에 띄운 채** 둔다. 뒤로 가면 측정이 멈춘다.
- 첫 실행은 모델(약 2.6GB)을 내려받고 해시를 확인한다. 이후 실행은 다운로드를 건너뛴다.
- `--ei repeats 3`은 시나리오 3개 × 발화 4개 × 3회 = 36턴이다. 시간이 없으면 `--ei repeats 1`(12턴).
- 화면에 진행 상태(`downloading`, `running_S1-…`, `completed`/`failed`)가 보인다.

끝나면 보고서를 가져온다:

```sh
adb -s SERIAL exec-out run-as org.emotiondiary.chatbaseline cat files/chat-report.json > docs/s26-response-eval/chat-report.json
```

`state`가 `completed`인지 확인한다. `failed`면 `error`에 원인이 있다.
S26 메모리 부족이나 GPU 실패로 로컬 단독 실행이 안 되면, 그 자체를 결과로 기록한다("S26에서 로컬 단독 실행 실패: 원인").

## 2. 우리 서비스 (앱 화면 녹화)

1. 같은 S26에 현재 앱을 설치한다. 과거 기록(RAG)이 답변에 끼어들지 않도록 **새 테스트 계정**으로 시작한다.
2. 대화 방식은 **같이 떠올리기**를 고른다(기준선과 같은 지침).
3. 녹화를 켠다: `adb -s SERIAL shell screenrecord --time-limit 180 /sdcard/S1-0.mp4`
4. `scenarios.json`의 발화를 순서대로 하나씩 입력·전송한다. 검토 화면이 뜨면 바로 확인 후 보낸다.
5. 녹화를 가져와(`adb -s SERIAL pull /sdcard/S1-0.mp4`) 프레임 단위로 넘기며 **전송을 누른 프레임 → 답변이 다 표시된 프레임** 시간을 잰다.
   검토 화면에서 머문 시간은 사람이 누른 시간이므로 뺀다.
6. `service-timing.csv`의 `service_ms`에 밀리초로 적는다. 반복 0의 **4번째 턴 답변 문장**은 `reply_text`에 그대로 복사한다(품질 평가용).
   `network`에는 Wi-Fi/LTE를 적는다.

시나리오마다 새 대화를 시작한다. 반복은 시간이 되는 만큼(기준선과 같은 횟수가 가장 좋다).

## 3. 품질 평가와 표

```sh
cd docs/s26-response-eval
python summarize.py judge --local chat-report.json --service service-timing.csv
```

- `judge-input.md`의 시나리오 블록을 `grading-prompt.md`의 프롬프트에 넣어 GPT에 채점받는다(시나리오당 2회).
- 점수를 `quality-scores.csv`에 A/B 그대로 적는다. `judge-key.json`은 채점이 끝날 때까지 열지 않는다.

```sh
python summarize.py summary --local chat-report.json --service service-timing.csv
```

`results.md`에 발표용 표(응답 시간 중앙값·최소·최대·n, 품질 평균)가 생긴다.

## 발표에 함께 적을 것

- 측정 기기(S26), 로컬 모델 이름·크기, 측정 횟수 n, 네트워크 조건
- 로컬 콜드 스타트 시간은 별도 표기
- 품질은 시나리오 3개·GPT 채점의 **예비 평가**
- 서비스 시간은 화면 녹화 기준이라 프레임 간격(약 16~33ms)만큼 오차가 있음
