# S26 Gemini Nano 동일인 판정 실험

이 APK는 포그라운드 Activity에서 Google ML Kit의 `com.google.mlkit:genai-prompt:1.0.0-beta5`를 호출한다. 같은 Qwen 시험에 사용한 합성 원문·후보·근거 지침으로 짧은 ID 판정을 시도한다. 빈 후보 목록에는 원래 형식을 쓰고, 미확정·허용되지 않은 ID·원문에 없는 근거·잘린 결과는 원래 형식으로 한 번 재확인한다. 실제 사용자 기록이나 클라우드 추론 경로는 포함하지 않는다. 준비 시 기기가 Google 모델을 다운로드할 수 있다. SDK가 포그라운드일 때만 추론하는 제약과 기기별 가용성은 [ML Kit GenAI 가이드](https://developers.google.com/ml-kit/genai)에 나와 있다.

## 빌드와 실행

Android SDK 36, build-tools 36.0.0, Gradle 9.3.1, JDK 17을 사용했다. 저장소 루트에서 다음 명령을 실행한다.

```sh
python app/tests/device/nano/prepare_fixtures.py ai/evaluation/pipeline-selection/native-timing-requests.json app/tests/device/nano/src/main/assets/requests.json
gradle -p app/tests/device/nano assembleDebug
adb -s SERIAL install -r app/tests/device/nano/build/outputs/apk/debug/S26NanoBenchmark-debug.apk
adb -s SERIAL shell am start -S -n org.emotiondiary.nanobench/.NanoActivity --ei repeats 3
```

단말 화면에서 `completed`, `not_available`, `failed` 중 하나가 표시된 뒤 수집한다. 기본 반복 횟수는 1이며 최댓값은 3이다. 앱은 매 단계 보고서를 앱 전용 파일에 원자적으로 교체한다.

```sh
adb -s SERIAL exec-out run-as org.emotiondiary.nanobench cat files/nano-report.json > nano-report.json
python app/tests/device/nano/score.py nano-report.json ai/evaluation/pipeline-selection/native-timing-requests.json nano-scored.json
python -m unittest discover -s app/tests/device/nano -p test_score.py
```

로그에는 SDK 가용성·모델 식별자(사용 가능할 때), 초기 준비 시간, 실제 문장별 첫 텍스트 및 판정 시간, 전체 응답이 들어 있다. `firstTextMs=-1`은 스트리밍 콜백에서 텍스트를 관측하지 못했다는 뜻이다. 각 호출 결과를 호스트의 기존 검증기로 다시 검사한다. Qwen의 문법 토큰 제약과 Nano의 앱 단 JSON 검증은 지원 기술이 다르다. SDK가 허용하는 시스템 지침 형태도 기록한다. 이 실험의 비교 대상은 **동일인 판정 구간**이며 탐지, E5 검색, 전송문 준비 시간은 별도 측정 대상이다. `UNAVAILABLE`·오류·미완료를 정확도나 지연으로 집계하지 않는다. [공식 프롬프트 API](https://developers.google.com/ml-kit/genai/prompt/android)
