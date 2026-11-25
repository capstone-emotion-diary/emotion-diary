# Android 네이티브 실행 검증

ARM64 Android 기기 또는 ARM64 실행을 지원하는 에뮬레이터에서 실행하는 검증이다.
일반 Linux 컨테이너의 Python/Node 검사, ARM64 교차 컴파일과 구분한다.
`/dev/kvm`이 없는 x86_64 클라우드에서는 이 테스트의 실행 통과를 주장하지 않는다.

## 준비와 실행

기존 [모델 준비](background-pipeline.md)의 해시 검증·내보내기를 마친 뒤 `ai/`에서
같은 범용 FP32 E5로 기준 토큰 ID와 벡터를 만든다. 합성 입력 16개만 포함한다.

```sh
python -m scripts.prepare_android_validation \
  --e5-dir models/multilingual-e5-small-portable \
  --models-dir runtime/android-models
```

Expo Android 프로젝트를 생성한 다음 `app/android/`에서 실행한다.

```sh
./gradlew :local-identity:assembleDebug :local-identity:assembleDebugAndroidTest \
  -PreactNativeArchitectures=arm64-v8a --no-daemon --max-workers=2
```

CI도 위 명령으로 테스트 APK까지 컴파일하고 `identity-arm64-device-tests` artifact로
보관한다. CI의 성공은 기기에서 테스트를 실행했다는 뜻이 아니다.

APK를 내려받거나 로컬 빌드 결과를 설치한다. 라이브러리 instrumentation APK는 앱 화면이나
Metro 없이 네이티브 클래스를 검사한다. 운영 앱 대신 이 테스트 APK를 사용한다.

```sh
adb -s DEVICE_SERIAL install -r -t app/modules/local-identity/android/build/outputs/apk/androidTest/debug/local-identity-debug-androidTest.apk
adb -s DEVICE_SERIAL shell pm list instrumentation
```

출력의 `instrumentation:PACKAGE/RUNNER (target=TARGET_PACKAGE)` 값을 그대로 아래에 넣는다.
테스트 대상은 `run-as`를 지원하는 디버그 패키지여야 한다. `ai/`에서:

```sh
python -m scripts.run_android_validation \
  --serial DEVICE_SERIAL \
  --package TARGET_PACKAGE \
  --runner PACKAGE/RUNNER \
  --models-dir runtime/android-models \
  --out runtime/android-device-validation.local-only.json
```

실행기는 로컬 파일의 해시와 설치된 runner/target, ARM64 ABI를 검사하고, 테스트 패키지의
내부 `files/identity-models/`에 모델을 배치한다. 기존 해당 경로의 모델은 교체된다.
기기의 앱 데이터 전체를 지우지 않는다. 합성 scope에만 테스트용 SQLite 기록을 남긴다.
동일 기기의 기본 전체 검사 5개 후 프로세스를 강제 종료하고, 두 번째 실행에서 저장한
내용이 남아 있는지 1개 검사를 실행한다. 예상 검사 수가 없거나 실패·충돌한 결과는
성공으로 기록하지 않는다. 다른 기기로 바꾸면 다시 모델 배치와 전체 검사를 실행한다.

실물 GPU에서 Qwen이 구동되는지 확인하려면 같은 명령에 `--require-vulkan`을 붙인다.

```sh
python -m scripts.run_android_validation \
  --serial DEVICE_SERIAL --package TARGET_PACKAGE --runner PACKAGE/RUNNER \
  --models-dir runtime/android-models --require-vulkan \
  --out runtime/android-vulkan-validation.local-only.json
```

기본 검사 중 Qwen 검사가 첫 로드와 재로드에서 장치 이름과 실제 GPU 가중치 할당을
확인한다. 이 옵션을 켜면 CPU 경로로 실행된 경우 실패한다. 결과 JSON의
`qwen_placement`에서 장치 이름과 가중치 바이트 수를 확인한다. 같은 단말에서 CPU 지연도
측정하려면 `-PlocalIdentityVulkan=false`로 APK를 별도 빌드하고 일반 검사를 실행한다.
모델, 판정 입력, 기기 온도와 예열 조건을 맞추고 로드와 요청 지연은 별도로 기록한다.

## 검증 항목과 한계

- APK에 포함된 실제 NER로 원문에서 사람·기관을 자동 탐지한다. 이름 끝 음절과 이모지 뒤
  원문 위치, 긴 문장의 마지막 이름이 보존되는지 검사한다.

- Android ICU/JNI SentencePiece의 토큰 ID 16개를 PC HF 기준과 정확히 비교한다.
- 실제 ONNX 벡터 16개를 비교한다. 384차원·유한값·L2 정규화와 코사인 ≥0.9999,
  최대 절대 오차 ≤0.001을 요구한다. Android와 PC가 같은 E5 파일인지 해시도 검사한다.
- SQLite의 오래된 CAS 거부, scope 격리, 벡터 저장, 16 MiB 초과 시 상태 보존,
  DB 재열기 및 프로세스 종료 후 영속성을 확인한다.
- 실제 E5와 Qwen이 함께 메모리에 있는 상태에서 JNI 추론, 진행 중 취소, 취소 후 재추론,
  해제 후 추론 거부, 재로드를 검사한다. Qwen의 강제 JSON grammar는 실행 경계를 확인하며
  동일인 판정 정확도 평가는 아니다. JNI가 취소 시 prefill/decode 실패를 반환할 수도 있다.
- `QwenRuntime`은 Expo 모듈과 테스트가 공유하는 JNI 경계다. 원문을 외부 HTTP 서버에
  전송하지 않는다. 모듈의 파일 해시 검증과 기존 JS 호출 계약은 유지한다.

이 테스트는 네이티브 실행 검사다. React Native bridge 전체 통합, 장시간 RAM
최댓값·발열·배터리·실사용 지연, WorkManager 및 OS 강제 종료 후 자동 실행을 검증하지 않는다.
실기 성능 측정은 별도이며, 에뮬레이터 결과를 휴대전화 성능으로 해석하지 않는다.

## 모델 판정 평가 지표

`scripts.evaluate_linking`은 기존 정확 일치 수와 오류 수에 더해 자동 확정/보류 사례 수,
잘못된 자동 확정, 정답도 보류인 사례, 추가 확인이 필요한 사례, 자동 처리율과 p50/p95
시간을 기록한다. 분모는 **사례 수**이며 멘션별 정확도와 구분한다. 자동 확정 정확도는
자동 확정 사례가 없으면 `null`이다. 오류 사례도 전체 자동 처리율의 분모에 포함한다.

`evaluation/linking-holdout-cases.json`의 12개는 기존 프롬프트를 바꾸기 전에 고정한
추가 합성 사례다. 실제 모델을 실행하기 전에는 결과나 정확도를 부여하지 않는다.
실행 후 그 결과로 프롬프트를 조정하면 이후에는 개발 집합으로 분류해야 한다.
이는 독립적인 대규모 한국어 일반화 평가를 대신하지 않는다.
