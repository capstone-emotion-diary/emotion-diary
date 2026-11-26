# Galaxy에서 Gemma 4 E2B 동일인 판정 비교

Google LiteRT-LM Android 0.20.0의 GPU 백엔드로 이름 1개·3개 합성 요청을 처리한다. 앱이 실행 중인 기기 안에서 원문과 후보를 검증한다. 후보 번호를 줄인 형식이 실패하거나 보류하면 원래 ID 형식으로 재확인한다. 실험용 APK에 정답을 넣지 않고 결과를 회수한 뒤 기존 파이프라인 검증기로 채점한다. [공식 Android API](https://developers.google.com/edge/litert-lm/android)

## 빌드와 측정

Android SDK 36, build-tools 36.0.0, Gradle 9.3.1, JDK 25를 사용했다. 배포된 LiteRT-LM 0.20.0의 Java 클래스 버전은 69이다. 저장소 루트에서 합성 입력을 만든 뒤 빌드한다.

```sh
python app/tests/device/nano/prepare_fixtures.py ai/evaluation/pipeline-selection/native-timing-requests.json app/tests/device/gemma/src/main/assets/requests.json
gradle -p app/tests/device/gemma assembleDebug
adb -s SERIAL install -r -t app/tests/device/gemma/build/outputs/apk/debug/S26GemmaBenchmark-debug.apk
adb -s SERIAL shell am start -S -n org.emotiondiary.gemmabench/.GemmaActivity --ei repeats 3
```

별도 검증 입력 19개를 측정하려면 빌드 전에 아래 첫 명령으로 정답을 뺀 자산을 만든다. APK를 다시 설치하고 두 번째 명령을 실행하면 고정된 19개를 한 번씩만 판정한다. 이때의 원본 회수·전송 준비 검증에는 `app/tests/device/gemma/holdout.py replay`를 사용한다.

```sh
python app/tests/device/gemma/holdout.py prepare app/tests/device/gemma/src/main/assets/holdout19.json
adb -s SERIAL shell am start -S -n org.emotiondiary.gemmabench/.GemmaActivity --ez holdout true --ez jsonMode true
```

잠금이 해제된 화면에서 실행한다. 첫 실행이 끝날 때까지 앱을 화면에 둔다. 기본 파일은 Android용 일반 패키지 `gemma-4-E2B-it.litertlm`이다. `--es profile gpu`로 Google이 WebGPU용으로도 배포하는 `gemma-4-E2B-it-gpu.litertlm`을 비교할 수 있다. 두 파일 모두 같은 고정 리비전에서 HTTPS로 내려받고 매 실행 SHA-256과 파일 크기를 확인한다. 기기에 이미 해당 파일이 있으면 다운로드를 생략한다. `--ez stageOnly true`는 파일 검증까지만 수행한다. `--ez jsonMode true`는 이름 판정 호출에 LiteRT-LM의 JSON Schema 출력 제약을 요청한다. 모델이 지원하는지는 실행 결과로 확인한다. [모델 파일과 프로필](https://huggingface.co/litert-community/gemma-4-E2B-it-litert-lm/tree/2e12bfd869b2962984f97a1f2a26807316d534cc)

```sh
adb -s SERIAL exec-out run-as org.emotiondiary.gemmabench cat files/gemma-report.json > gemma-report.json
python app/tests/device/nano/score.py gemma-report.json ai/evaluation/pipeline-selection/native-timing-requests.json gemma-scored.json
```

보고서의 `initializeMs`는 모델 확인 이후부터 엔진 초기화까지, `firstTextMs`는 개별 시도 시작부터 비어 있지 않은 텍스트 콜백까지, `totalJudgeMs`는 짧은 후보 번호 시도와 필요한 재시도를 포함한다. 단말에서 판정한 뒤 독립 채점에서 행동·지목 대상·최종 인물이 모두 맞아야 `goldExact`가 참이다. 짧은 텍스트 두 종류를 반복하므로 더 넓은 모집단의 오연결률을 추정하려면 별도 홀드아웃 입력이 필요하다. 모델 준비·NER·E5·전송문 생성 비용은 개별 판정 시간에 포함되지 않는다. 엔진을 GPU로 요청했다는 기록과 실제 런타임에서 GPU를 사용했는지 확인한 로그를 구분하여 보관한다.

같은 기본 입력에서 `--ez jsonMode true --ez speculate true`를 함께 주면 모델에 내장된 초안 생성기를 켤 수 있다. 0.20.0에서 `MTP Drafter - Success rate`와 `speculative_decoding_off=false`까지 확인한 실측은 [기기별 응답 원본과 실험 요약](../../../../ai/evaluation/pipeline-selection/s26-gemma-nano-paired.json)에 있다.

## 다른 모델에 결과를 적용할 때

기존 Qwen 문법은 이름 표현 수에 맞춰 결정 개수를 고정하고 각 위치에서 가능한 후보 ID와 근거도 제한한다. 이번 Gemma의 JSON Schema는 필드 이름과 자료형을 제약하고, 출력 뒤 검증기가 결정 수·대상·원문 근거를 검사한다. 독립 입력에서는 결정 수부터 틀려 두 번 시도해도 거부된 사례가 나왔다. 다음 비교에서는 각 요청의 표현 개수와 후보 목록으로 위치별 스키마를 만들고, 새로 봉인한 입력으로 오연결·보류를 검증하는 것이 적절하다.
