# Android에서 소형 한국어 동일인 판정기 측정

이 테스트는 보관한 24편 중 모델이 호출된 19편·33표현에서 증류 판정기의 ARM CPU 실행만 측정한다. 입력은 PC의 실제 검색 결과를 사용해 만든 후보 특징이다. 탐지, 임베딩, 후보 특징 계산, 재시도, 마스킹은 이 시간에서 제외한다. 앱에는 네트워크 권한이 없다.

저장소 루트에서 실행한다. 실기에 사용한 두 ONNX 파일을 함께 제공한다. 직접 학습한 가중치를 비교하려면 두 번째 인수에 해당 디렉터리를 지정한다. [학습 재현 방법](../../../../ai/evaluation/pipeline-selection/identity-student/README.md)

Python 환경에는 프로젝트 AI 의존성과 ONNX Runtime이 필요하다.

```sh
python app/tests/device/student/prepare.py ai/evaluation/pipeline-selection/identity-student/bundles.json.gz ai/evaluation/pipeline-selection/identity-student/models app/tests/device/student/src/main/assets
gradle -p app/tests/device/student assembleDebug
adb -s SERIAL install -r app/tests/device/student/build/outputs/apk/debug/IdentityStudentBenchmark-debug.apk
adb -s SERIAL shell am instrument -w org.emotiondiary.studentbench/.Runner
adb -s SERIAL shell run-as org.emotiondiary.studentbench cat files/report.json
```

Gradle 9.3.1, Android SDK 36, Android Gradle Plugin 9.1.0, ONNX Runtime Android 1.23.2로 빌드했다. AndroidManifest에 선언한 instrumentation이 샘플 33개의 묶음을 FP32와 INT8 각각 한 번 예열한 뒤 10회씩 교차 측정하고, 각 샘플의 1순위를 PC에서 나온 값과 대조한다. [S26 측정값](../../../../ai/evaluation/pipeline-selection/identity-student/s26-head.json)
