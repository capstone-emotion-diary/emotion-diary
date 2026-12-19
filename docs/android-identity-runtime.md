# Android 백그라운드 대상 연결 런타임

전체 호출 방법은 [백그라운드 파이프라인](background-pipeline.md)을 참고한다.
호출자는 원문을 넘긴다. 백그라운드 모듈이 사람·기관과 연락처를 찾고 동일인 판정과 치환을 수행한다.

## 구현

- 이름·기관 탐지는 기기의 ONNX Runtime에서 한국어 KoELECTRA FP32로 실행한다.
  WordPiece 위치를 원문의 유니코드 코드 포인트에 대응시키고 긴 입력은 겹치는 창으로 나눈다.
  연락처는 규칙으로 별도 처리한다. 모델 준비나 탐지 실패는 호출자에게 전달한다.

- ARM64의 Qwen3는 llama.cpp b11879 고정 커밋 `c49edf0963a76d5e78b2a7278c9bd5b71d26c84f`를
  사용한다. 기본 빌드는 지원되는 물리 Vulkan GPU를 먼저 선택한다. 선택한 장치의
  모델 가중치 버퍼 할당을 확인한 뒤 GPU 로드 성공을 반환한다. 지원 장치가 없으면
  CPU에서 실행한다. 선택한 GPU의 모델·컨텍스트 초기화 실패, 파일 검증 오류,
  취소는 호출자에게 전달한다. 추론 스레드는 2개, 문맥은 4,096토큰, 최대 출력은
  768토큰이며 thinking은 비활성화한다.
- E5: ONNX Runtime Android 1.23.2 CPU, SentencePiece 0.2.1, HF Unigram ID·점수 및
  Precompiled 문자 정규화 보존, query/passage 접두사, mask mean pooling + L2.
  > =512 토큰은 자르지 않고 거부한다. ARM 전용 파일이 없는 고정 revision에서는 범용
  > `model.onnx`를 사용하며 ARM 최적화 성능을 보장하지 않는다.
- 입력별 GBNF로 멘션별 판정 수·후보 ID·앞선 멘션 ID·원문 인용을 제한한다.
  TypeScript에서 유형·근거·별칭 충돌·명시적 새 대상 단서·지칭의 문맥 근거를 다시 검증한다.
- 사용자별 SQLite 메모리, 캐시, 원문 snapshot, 동일 대상 토큰 재사용, 신규 그룹당 1회 발급,
  미확정 보류, 사용자 확인 API, 치환·왕복 복원·허용 토큰에 한정한 응답 복원.
- 추론은 DB 잠금 밖에서 실행하고 CAS 트랜잭션으로 확정한다. 다른 확정이 먼저 이루어지면
  오래된 계획은 거부한다. 같은 요청 ID의 재전송은 기존 결과를 반환한다.
- E5와 Qwen은 앱 내부 `files/identity-models/`에 배치하고 로딩 전에 SHA-256을 검증한다.
  NER은 APK에 포함하고 최초 사용 시 검증된 파일을 앱의 백업 제외 디렉터리에 준비한다.
  원문은 기기 밖 추론 서버로 전송하지 않는다. DB는 `noBackupFilesDir`에 저장한다.
- Android 대화 상단 또는 **설정**의 **민감한 말 돌려 말하기**(문장 추상화)는 계정별로 저장하며 기본값은 끄기다.
  켜려면 [pr34-models-v1](https://github.com/capstone-emotion-diary/emotion-diary/releases/tag/pr34-models-v1)의 Android 모델 묶음에서
  `classifier.onnx`, `classifier-tokenizer.json`, `cleaner.gguf`, `cleaner-adapter.gguf`, `cleaner-instruction.txt`를
  앱 전용 `files/generalization-models/`에 배치한다. 앱은 첫 추론 전에 `generalization-assets.json`의 해시를 검증한다.
  문장 추상화를 켜면 기기에서 마스킹한 문장을 KcELECTRA 분류기로 한 문장씩 평가한다.
  `generalization-assets.json`의 `threshold`(0.15) 이상인 문장만 Cleaner로 다시 쓴다.
  점수가 기준 미만이거나 Cleaner가 같은 문장을 반환하면 마스킹한 문장을 유지한다.
  특수 토큰을 포함해 128토큰을 넘는 문장이 있거나 분류 결과가 유효하지 않으면 전송을 중단한다.
  문장 추상화를 끄면 분류와 재작성을 모두 건너뛰고 마스킹한 문장을 사용한다.
  본문은 대화의 **보낸 내용 보기**에서 확인할 수 있다. 재전송은 대기열에 저장한 본문을 사용한다.
- Qwen 취소·120초 제한·해제, E5 직렬 실행·해제와 모듈 종료 정리를 제공한다.
  모델을 교체하면 이전 파이프라인 인스턴스는 추론을 계속할 수 없다.
- Python 코드 포인트 오프셋과 JS/Kotlin UTF-16 차이를 이모지 테스트로 확인한다.

## 빌드

`app/`에서 `npm ci`, `npx expo prebuild --platform android --no-install`,
`npx expo run:android`로 개발 빌드를 만든다. Expo Go에서는 사용할 수 없다.
NER의 고정 버전·해시는 `app/modules/local-identity/android/src/main/assets/ner-assets.json`에 있다.
Gradle은 빌드 시 검증된 자산을 APK에 포함한다. 오프라인 빌드에서는
`-PlocalIdentityNerDir=/absolute/path/to/korean-pii-ner`로 파일을 제공한다.
E5와 Qwen은 별도로 배치한다. 기존 앱 화면이나 작업은 `openBackgroundPipeline`으로 모듈을 연다.

Vulkan 빌드에는 호스트 C++ 컴파일러와 셰이더 컴파일러 `glslc`가 필요하다.
Ubuntu 24.04에서는 `g++`, `glslc`, `ninja-build`를 설치한다. Windows x64에서는
Visual Studio C++ 개발자 명령 프롬프트에서 Vulkan SDK의 `glslc`를 사용한다.
Android NDK와 프로젝트가 지정한 CMake도 필요하다. `glslc` 경로를 직접 지정하려면
Gradle에 `-PlocalIdentityGlslc=/absolute/path/to/glslc`를 전달한다. 같은 기기의
CPU 기준선은 Gradle에 `-PlocalIdentityVulkan=false`를 주어 별도 APK로 만든다.

`localIdentity.loadModel()`의 반환값과 `localIdentity.getLoadedModelInfo()`에서
`backend`, `device`, `gpuModelBytes`, `fallbackReason`을 확인할 수 있다.
Vulkan이면 선택한 장치 이름과 해당 GPU의 모델 가중치 버퍼 크기(바이트)가 기록되고
`fallbackReason`은 `null`이다. CPU면 해당 크기는 0이며, 지원 장치가 없으면
`no_supported_physical_vulkan_gpu`, Android의 Vulkan 로더가 1.2 미만이면
`vulkan_loader_below_1_2`, CPU 전용 빌드이면 `vulkan_build_disabled`다.
이 크기는 GPU 전체 메모리 사용량과 구별한다.

x86_64 에뮬레이터용 Gradle 빌드는 `-PlocalIdentityAbi=x86_64 -PreactNativeArchitectures=x86_64`를 사용한다.
x86_64 Android 에뮬레이터의 gfxstream에서 NVIDIA 하드웨어가 가상 Vulkan 장치로
표시되는 경우도 지원한다. 로더와 GPU의 Vulkan 버전은 별개이므로, GPU에 Vulkan 1.3이
표시되어도 로더가 1.1인 이미지에서는 CPU로 실행한다. `adb logcat -s DiaryCleaner`
에서 Cleaner의 백엔드, 처리 시간과 오류 코드를 확인할 수 있다. 입력과 출력은 로그에 남기지 않는다.
Android 14 gfxstream은 `storageBuffer16BitAccess`를 Vulkan 코어 기능으로 제공한다.
빌드할 때 고정 버전 ggml의 장치 생성 코드를 보정해, `VK_KHR_16bit_storage` 확장 이름은
장치가 열거한 경우에만 활성화한다. 16비트 저장 기능 검사는 계속 수행한다.

## 검증 경계

PC HF와 내보낸 SentencePiece 자산은 한글 자모·이모지·공백을 포함한 16개 토큰 ID 사례로
비교한다. PC의 Python/TypeScript 테스트, CI의 Android ARM64 컴파일, 실제 기기의 실행은
서로 다른 검증이다. 실제 Android의 ICU 버전별 토큰 ID/벡터 비교, NER+E5+Qwen 동시 RAM,
지연·발열·취소 성능은 실기에서 추가 측정해야 한다. 짧은 합성 평가 통과를 일반 한국어
동일인 판정 정확도로 간주하지 않는다.

토큰·벡터 비교, SQLite 영속성 및 Qwen 취소·재로드를 실행하는 네이티브 테스트와 ADB
도구는 [Android 기기 검증](android-device-validation.md)을 참고한다. 테스트 APK 컴파일과
실제 기기 실행 결과는 분리해서 기록한다.

사후 병합·분리와 서버 대표 ID 동기화는 기존 전송 계약 밖의 후속 범위다.
이미 서버에 저장한 토큰을 자동 재작성하지 않는다. 현재 SQLite JSON 상태는 사용자당
16 MiB에서 명시적으로 중단하며, 대규모 장기 보관은 별도 마이그레이션이 필요하다.
