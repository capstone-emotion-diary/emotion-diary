# Android 로컬 분류·일반화

`openBackgroundConversation()`의 전송 경로에서 마스킹 확정 후 로컬 분류기 v13을 실행한다. 문장별 점수가 0.5 이상일 때만 Privasis-Cleaner-4B v22를 호출한다. 서버에는 처리된 `masked_text`와 기존 토큰 참조만 보낸다. HTTP 스키마는 바뀌지 않는다.

## 모델 준비

모델 파일은 비공개 GitHub 저장소의 [`pr34-models-v1` 릴리스](https://github.com/capstone-emotion-diary/emotion-diary/releases/tag/pr34-models-v1)에서 받는다. Android 모델을 사용하는 CI 빌드는 이 릴리스에서 두 조각을 자동으로 내려받아 순서대로 결합하고 검증한다. 개발 빌드에 사용하는 가중치의 출처는 이 릴리스 태그와 아래 체크섬으로 고정한다.

| 용도 | 릴리스 파일 | ZIP 파일 전체의 SHA-256 |
| --- | --- | --- |
| Android 설치·실행용. 변환된 모델 5개, 모델 목록, 분류기 검증 사례 포함 | `android-generalization-pr34-models.zip.001`, `android-generalization-pr34-models.zip.002` | `d60d34f44f7ddd4b958269f19c5113243fcfe4b9db026cabdb76b124e201b1ab` |
| 모델 변환 재현용. 팀이 학습한 v13 분류기, v22 LoRA 어댑터와 지시문 포함 | `generalization-v13-cleaner-v22-portable.zip` | `65b642325055535f7cdcd5242b24ebb6f2b48adbcf2f7d7508fa3aa0934b6192` |

### Android용 파일 설치

PR #34 브랜치를 푸시하면 `S26 transmission benchmark APK` 워크플로가 ARM64 Vulkan 벤치마크 앱을 빌드한다. 완료된 실행의 `s26-transmission-benchmark-with-models`에는 APK와 결합·검증된 Android ZIP이 함께 들어 있다. 이 ZIP은 아래 결합 단계를 건너뛰고 설치 명령에 바로 넣을 수 있다. APK 설치와 앱 전용 저장소에 모델 배치는 별도 단계이며, 아래 S26 벤치마크 명령이 두 작업을 수행한다.

팀이 처음 공유한 파일은 [Android용 ZIP](https://drive.google.com/file/d/1bLY5Bp-BvK0QMVUYs_RYS939zMjBpxmH/view)과 [변환 재현용 원본 ZIP](https://drive.google.com/file/d/1NQ7Gf04zXT-pHFcCxJ07La1RbdMJInPo/view)이다. 자동 빌드는 GitHub Release를 사용하므로 Drive 로그인이 필요 없다.

로컬 기기 테스트에서는 릴리스 파일 `.001`과 `.002`를 같은 폴더에 내려받는다. Windows 명령 프롬프트에서 그 폴더를 열고 다음과 같이 원래 ZIP을 복원한다.

```bat
copy /b android-generalization-pr34-models.zip.001+android-generalization-pr34-models.zip.002 android-generalization-pr34-models.zip
```

준비용 PC에서 저장소 루트로 이동해 다음 명령을 실행한다.

```sh
cd ai
python -m scripts.install_pr34_model_bundle --archive /path/to/android-generalization-pr34-models.zip --out runtime/pr34-generalization-models
```

이 명령은 PC에 검증된 모델 디렉터리를 준비한다. Android 개발 빌드를 설치한 뒤 아래 기기 측정 명령의 `--generalization`에 이 디렉터리를 지정하면 측정 앱의 전용 저장소에 모델을 배치한다. APK 빌드와 모델 배치는 별도 단계다.

### 원본에서 Android 모델 다시 만들기

`generalization-v13-cleaner-v22-portable.zip`을 풀고 아래 순서로 진행한다. 분류기는 FP32 ONNX, 4B Cleaner는 Q4_K_M 기본 모델과 FP16 LoRA 어댑터를 사용한다.

1. 준비용 PC에 `ai/requirements-generalization-export.txt`를 설치한다. 추가 학습은 필요 없다.
2. 공식 llama.cpp의 `convert_lora_to_gguf.py`로 `cleaner-v22/adapter`를 FP16 GGUF로 변환한다. 검증에 사용한 변환기 버전은 b11926이다. 원본은 `nvidia/Privasis-Cleaner-4B` revision `187da88fea4faaaf64566a713dc6b776ec79b820`이다. 원본 GGUF는 `mradermacher/Privasis-Cleaner-4B-GGUF`의 `Privasis-Cleaner-4B.Q4_K_M.gguf`를 사용한다.
3. 저장소의 `ai` 디렉터리에서 준비 명령을 실행한다.

```sh
python -m scripts.prepare_generalization_android \
  --classifier-dir /path/to/classifier-v13/model \
  --cleaner-dir /path/to/cleaner-v22 \
  --base-gguf /path/to/Privasis-Cleaner-4B.Q4_K_M.gguf \
  --adapter-gguf /path/to/adapter-v22.gguf \
  --out /path/to/empty-generalization-models
```

명령은 동적 길이 FP32 ONNX를 만들고 PyTorch와 ONNX 점수·판정을 비교한다. `generalization-assets.json`에는 파일별 SHA256과 모델/지시문 버전 식별자가 들어간다. 생성한 manifest가 `app/modules/local-identity/android/src/main/assets/generalization-assets.json`과 다르면 재현성·정확성을 검증한 뒤 함께 교체한다. 파일 이름만 맞추거나 체크섬 검사를 끄지 않는다.

출력의 다섯 모델 파일과 `device-parity.json`을 개발 빌드의 앱 전용 `files/generalization-models/` 디렉터리에 배치한다. 개발 시에는 `adb push`로 `/data/local/tmp/`에 올린 뒤 `adb shell run-as <실제 개발 빌드 package ID>`에서 앱 파일 디렉터리로 복사할 수 있다. 운영 배포 시에는 앱 전용 저장소로 원자적으로 설치하는 별도 모델 공급 기능이 필요하다. APK에 수 GB 모델을 직접 넣지 않는다. 현재 모듈은 추론 중 모델이나 입력 문장을 다운로드/업로드하지 않는다.

원본 출처와 조건:

- https://huggingface.co/beomi/KcELECTRA-small-v2022
- https://huggingface.co/nvidia/Privasis-Cleaner-4B
- NVIDIA의 비상업적 연구·평가 조건과 동봉한 라이선스를 따른다. 모델 파일 배포는 별도 조건을 확인한다.
- 라이선스 사본은 Android assets의 `third-party/generalization/`에 둔다.

## 앱 호출 및 메모리

기존 `openBackgroundPipeline()`로 마스킹 준비·확정을 수행하고 그 파이프라인으로 `openBackgroundConversation()`을 연다. `send()`, `amendMemory()`, `diaryEdit()`가 공통 일반화 경계를 거친다. 모델이 없거나 로드/추론/검사에 실패하면 원문으로 대체하지 않고 요청을 중단한다. 사용자 화면은 이 오류를 처리해야 한다.

FP32 분류기는 ONNX Runtime CPU로 실행한다. 4B Cleaner와 LoRA는 실제 Vulkan GPU를 선택해 가중치와 어텐션 연산을 올린다. GPU 메모리에 모델 가중치가 배치된 경우에만 `backend: vulkan`을 보고한다. 지원 GPU가 없거나 CPU 전용 빌드에서는 CPU를 사용하고 이유를 기록한다. 선택한 GPU에서 모델을 불러오지 못하면 오류로 전송을 보류한다. 모델은 첫 필요 시 준비하며 `localGeneralization.cancel()`로 Cleaner를 취소하고 `await localGeneralization.unload()`로 두 모델을 해제한다. 앱 백그라운드 전환/메모리 압박 시 이 해제 API를 연결한다. Qwen/E5/NER와 동시 상주하는 비용은 기기별로 측정해야 한다.

분류기 최대 입력은 특수 토큰 포함 128토큰이다. 문장 경계로 나누되, 한 문장이 제한을 넘으면 뒷부분을 버리지 않고 차단한다. 4B는 4096 문맥, 최대 출력 512토큰, 120초 시간 제한을 사용한다. 일반화 출력의 토큰 삭제·변경·반복·순서 차이와 전화번호·이메일·실명·기관명 노출은 전송을 차단하지 않으며 문장도 자동 복구하지 않는다. `entity_refs`만 실제 출력에 남은 정식 토큰으로 다시 계산한다. 빈 출력, 길이 초과, 모델 제어 헤더, 모델 실패 검사는 유지한다. 일반화 전 원문 탐지·마스킹 및 마스킹 결과의 연락처 검사는 유지한다.

출력 허용 정책은 모델 버전 뒤 `:output-forward-v2` 식별자로 구분하므로 기존 세션 대신 새 세션을 사용한다. 로컬에서는 일반화 출력의 연락처를 HTTP 요청에 그대로 넣지만, 서버의 기존 연락처 검사는 유지한다. 따라서 전화번호·이메일이 남은 대화 입력·기억 수정·일기 수정 요청은 서버에서 `unmasked_contact`로 거절된다. 독립 마스킹·기억 API 및 외부 LLM 응답 검사도 유지한다. 실명·기관명이 남아 있으면 서버와 외부 LLM에 전달될 수 있다. 서버의 기존 토큰 문법 검사와 응답 복원 검사는 변경하지 않는다. 따라서 `[Person_001]` 등 서버 문법에 맞지 않는 출력도 클라이언트에서는 HTTP 요청을 보내지만 서버가 거절할 수 있고, 새로 만들어진 알 수 없는 토큰은 응답 복원이 실패할 수 있다. 토큰을 삭제한 경우 해당 대상 연결 정보가 문장에 남지 않는다.

## 재시도·기억 분리

Cleaner가 문장을 바꾸면 기기에서 등록된 사람·기관과 별칭, 이번 요청에서 가린 이름을 다시 대조하고 토큰을 제외한 텍스트에 NER를 실행한다. 이전 버전에서 캐시된 문장을 다시 보내거나 저장 도중 등록 정보가 바뀌었을 때도 현재 기준으로 검사한다.

대화와 기억 수정의 기본 전송 한도는 유니코드 코드 포인트 2,000개다. 서버에서 `CONVERSATION_MAX_MESSAGE_CHARS`를 바꿨으면 `openBackgroundConversation`의 `maxMessageChars`에도 같은 값을 준다. 새 대화 턴이 한도를 넘으면 전송 대기열에 넣기 전에 중단한다. 서버가 길이 초과로 요청을 거절한 경우 대기열을 해제하므로 수정한 메시지를 새 요청 ID로 보낼 수 있다. 연결이 끊겨 서버 처리 여부를 알 수 없으면 기존 대기 요청을 유지한다. 일기 수정에는 서버의 별도 20,000자 한도를 적용한다.

원문 마스킹 결과는 로컬 요청 레코드에 보관하고 전송용 결과는 서버별 일반화 캐시에 따로 저장한다. 같은 어댑터에서 동일 요청이 겹치면 진행 중인 추론을 공유한다. 추론 뒤 저장 상태가 바뀌면 현재 요청·모델 버전을 다시 검증하고 저장만 재시도한다. 네트워크 재시도는 저장된 결과를 재사용한다.

일반화 버전별로 새 `registry_id`를 발급하므로 이전 일반화 전 서버 기억을 새 세션의 검색에 섞지 않는다. 모델이 바뀌거나 버전 표기가 없는 과거 세션에서도 대화·일기를 열람하고 개별 기억이나 해당 세션의 기억 전체를 삭제할 수 있다. 새 메시지 전송, 내용 수정, 일기 생성·확정은 같은 버전의 세션에서만 허용한다. 이전 세션을 재전송하거나 이어 쓰려 하면 `generalization_changed_start_new_session`을 반환한다.

대화 목록 조회는 로컬 데이터의 버전을 바꾸지 않는다.

## 검증

```sh
cd app
node --test tests/*.test.mjs
npm run check
```

Android CI는 ARM64 라이브러리와 instrumentation APK를 컴파일한다. 기기 실행은 별도다. 모델을 배치한 실제 기기에서 `GeneralizationRuntimeTest`를 실행하면 내보낸 토크나이저 ID·FP32 점수 및 4B 로딩/토큰 출력을 확인한다. 준비 명령의 `device-parity.json`을 같은 파일 디렉터리에 넣어야 한다. 추론 시간은 앱/기기 내부 단조 시계로 측정하고 모델 로딩·워밍업·일반화를 분리해 기록한다.

## 의미 보존 평가

합성 한국어 입력과 판정 기준은 [실기기 검증용 12개 사례](../app/tests/fixtures/device-generalization-cases.json)에 있다. 각 사례의 입력, 마스킹 결과, 실제 전송 직전 문장을 나란히 읽고 주체·부정·정정·시점·불확실성이 보존되는지 판정한다. 민감한 금액이나 세부 용도를 더 넓은 표현으로 바꾸더라도 최종 사실과 화자가 구분한 관계는 보존해야 한다. 예를 들어 회비를 쓰려다 그만두고 자기 돈으로 결제한 사람을 회비를 쓴 사람으로 기록하면 의미가 뒤집힌 것이다.

분류기만 통과한 사례, Cleaner가 실제로 실행된 사례, 보호 검사에서 전송을 보류한 사례 수를 각각 기록한다. 합성 출력으로 검증한 앱 회귀 테스트와 팀 모델을 실행한 단말 평가의 결과를 구분한다.

## Galaxy S26 전송 직전 실측

`S26 transmission benchmark APK` 워크플로의 `s26-transmission-benchmark` 아티팩트는 독립 패키지 `com.capstone.emotiondiary.benchmark`다. 운영 앱과 같은 Expo·Hermes, 로컬 SQLite, 자동 탐지·동일인 판정 및 일반화 어댑터를 사용한다. 실제 메시지를 보내기 직전 전송 함수에 진입한 시각을 기록한다. 기기와 PC 사이의 제어·결과 수집에는 ADB 루프백을 쓴다. 공개 고정 지침 캐시와 ARM64 Vulkan을 켠 Release 빌드이며, 테스트 앱 전용 저장소에 모델을 설치하기 위해 이 패키지만 `run-as`를 허용한다.

S26을 ADB에 연결한 뒤 저장소 `ai/`에서 실행한다. `--e5`에는 E5 Android 내보내기의 manifest와 세 파일이 필요하고 `--qwen`에는 검증한 4B 파일을 지정한다. 일반화는 앱에 고정한 해시와 일치하는 다섯 파일을 요구한다.

```sh
python -m scripts.run_s26_transmission_benchmark \
  --serial DEVICE_SERIAL --apk /path/to/app-release.apk \
  --qwen models/Qwen3-4B-Q4_K_M.gguf --e5 runtime/android-models \
  --generalization /path/to/verified-generalization-models \
  --out runtime/s26-transmission.local-only.json
```

Samsung Remote Test Lab에서는 RDB 연결 후 위 명령에 `--rtl`을 추가한다. 해당 옵션과 함께 빌드된 새 벤치마크 APK가 필요하다. OpenSSL이 PATH에 없으면 `--openssl`로 실행 파일 위치를 지정한다. PC의 루프백 포트 18764·18765가 비어 있어야 한다. 테스트 앱의 Android instrumentation이 실행 시 생성한 인증서를 신뢰해 로컬 HTTPS로 모델을 받고, 허용된 파일의 SHA-256을 확인한 뒤 앱 전용 저장소에 배치한다. 이 설치 시간은 전송 준비 시간에서 제외한다.

일반화 모델을 아직 배치할 수 없으면 `--generalization` 대신 `--mask-only`를 사용하여 마스킹 기준선만 잰다. `--cases quiet-tea one-person three-people` 등으로 합성 입력을 선택할 수 있다. 각 입력·모드별 첫 실행 전에 모델을 해제하고, 같은 프로세스에서 기본 세 번 반복한다. 매번 세 명을 동일하게 등록한 새 SQLite 범위를 사용하여 이전 응답이 재사용되지 않는다. 첫 실행에는 필요해진 모델의 검증과 로드가 포함된다. 발송 준비가 막히면 이유와 경과 시간을 별도 기록한다.

결과 JSON에서 `readyMs`는 원문 입력부터 전송 직전까지의 시간이다. `classify`와 `cleanMs`는 실제 호출 횟수와 시간을 담는다. `masked`와 `outgoing`을 각 사례의 `expectedFacts`·`forbiddenReversals`와 대조해 보존·누락·반전을 판정한다. 동일 입력 반복은 독립적인 의미 정확도 표본에 더하지 않는다. 수집 완료와 의미 검증은 구별하며, Cleaner 호출 및 바뀐 출력이 없는 결과만으로 일반화 성능을 평가할 수 없다. 측정 후 `adb -s DEVICE_SERIAL uninstall com.capstone.emotiondiary.benchmark`로 테스트 앱의 로컬 모델·합성 기록을 제거한다.

### 2026-11-26 마스킹 기준선

커밋 `cb4ff4a`를 Galaxy S26 SM-S942N에서 실행했다. 합성 입력 12개를 첫 실행 1회와 예열 후 3회씩 측정했고, 48회 모두 전송 직전까지 도달했다. 지인 세 명을 동일하게 등록했다. 팀의 v13 분류기와 v22 어댑터를 확보하지 못해 일반화는 껐다.

| 입력 | 첫 실행 | 예열 후 중앙값 |
| --- | ---: | ---: |
| 이름 없이 원문이 그대로 보존된 9개 입력 | 0.63~0.70초 | 0.103초 (27회) |
| 전화한 사람 이름 1개 | 25.48초 | 6.64초 |
| 약속 참석자·불참자 이름 3개 | 26.01초 | 14.43초 |
| 여행표를 알아본 문장 | 18.20초 | 6.58초 |

이름이 있던 두 입력은 토큰을 등록 이름으로 치환하면 원문과 일치했다. 여행표 사례에서는 네 번 모두 “오늘은 표만 알아봤어”가 “오늘은 `[PERSON_003]`만 알아봤어”로 바뀌었다. 티켓이 등록 인물로 바뀌면 대화와 일기의 사실도 달라질 수 있다. 예비 측정과 중복된 요청은 집계에서 제외했다. [사례별 전송문과 측정값](../ai/evaluation/pipeline-selection/s26-generalization-masking-baseline.json)

## 남은 한계

형식 검사를 통과해도 세부 단서가 남거나 문장의 의미가 바뀔 수 있다. 기기 실행 결과와 의미 평가 결과를 별도로 기록한다.

단말 결과의 `cleanerPlacement`는 Cleaner의 실행 장치, 모델 가중치의 GPU 바이트 수, CPU 대체 사유를 담는다. 해당 모델을 불러오기 전과 해제 후에는 `null`이다. 이름 판정 Qwen의 배치는 별도 `qwen` 필드에 기록한다. Android 계측 테스트를 `-e requireVulkan true`로 실행하면 Cleaner가 실제 GPU에 가중치를 배치하고 토큰을 유지한 답을 생성해야 통과한다.
