# 모델을 포함한 Android APK 빌드

전체 모델 빌드는 인물 판정 파일 4개와 문장 일반화 파일 5개를 APK에 포함한다. 기본 Android 빌드와 단위 테스트는 이 9개 파일을 준비할 필요가 없다. 기존 개인정보 탐지용 NER 자산은 두 방식 모두 기존 절차로 준비한다.

## 입력 파일

| 디렉터리 | 준비할 파일 | 기준 |
| --- | --- | --- |
| 인물 판정 | `qwen.gguf`, `e5.onnx`, `e5-normalizer.model`, `e5-tokenizer.model` | `app/modules/local-identity/android/offline-identity-lock.json` |
| 문장 일반화 | `classifier.onnx`, `classifier-tokenizer.json`, `cleaner.gguf`, `cleaner-adapter.gguf`, `cleaner-instruction.txt` | `app/modules/local-identity/android/src/main/assets/generalization-assets.json` |

인물 판정에는 Qwen3-1.7B Q4_K_M과 다국어 E5의 범용 FP32 ONNX를 사용한다. `ai/scripts/setup_model_benchmark.py`와 `ai/scripts/export_android_models.py`가 Qwen 변환과 Android 토크나이저 생성을 담당한다. E5 입력은 `ai/`에서 `python -m scripts.setup_embedding --variant portable`로 받는다. [Qwen 원본](https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/tree/90862c4b9d2787eaed51d12237eafdfe7c5f6077) · [E5 원본](https://huggingface.co/intfloat/multilingual-e5-small/tree/614241f622f53c4eeff9890bdc4f31cfecc418b3)

일반화 자료는 프로젝트의 `pr34-models-v1` 릴리스에 있다. `android-generalization-pr34-models.zip.001`과 `.002`를 숫자 순서대로 바이너리 결합한다. 결합한 ZIP은 2,598,287,876바이트이고 SHA-256은 `d60d34f44f7ddd4b958269f19c5113243fcfe4b9db026cabdb76b124e201b1ab`이다. 압축을 푼 뒤 표의 5개 파일이 있는 디렉터리를 지정한다. [프로젝트 모델 릴리스](https://github.com/capstone-emotion-diary/emotion-diary/releases/tag/pr34-models-v1)

## 패키징

Python 3.10 이상을 사용한다. 저장소 루트에서 아래 명령을 실행한다. 출력은 모델 전용 디렉터리이며 경로는 절대 경로로 지정할 수 있다. 모델과 생성된 조각은 Git 바깥에 보관한다.

```sh
python app/modules/local-identity/android/stage_offline_models.py \
  --identity-dir /models/identity \
  --generalization-dir /models/generalization \
  --output /build-assets/emotion-diary/offline-models
```

준비 도구는 원본 SHA-256을 검사하고 파일 하나를 최대 64 MiB씩 나눈다. 각 조각은 생성 시각을 고정한 독립 gzip이다. 모든 조각을 다시 풀어서 원본과 일치하는지 확인한 뒤 완성된 디렉터리를 공개한다. 기존 출력이 있으면 무결성을 다시 검사한다.

Android 프로젝트가 없는 작업 복사본은 `app/`에서 `npx expo prebuild --platform android`를 먼저 실행한다. `app/android/`로 이동해 다음과 같이 전체 모델 빌드를 선택한다. Windows에서는 `gradlew.bat`를 사용한다. Python 실행 파일을 별도로 지정하려면 `-PlocalIdentityPython=/path/to/python`을 추가한다.

```sh
./gradlew :local-identity:packageOfflineApk \
  -PlocalIdentityFullModels=true \
  -PlocalIdentityModelAssetsDir=/build-assets/emotion-diary
```

이 목표는 `:app:assembleRelease`로 앱을 빌드하고 모델별 SHA-256과 조각의 순서 및 크기를 확인한 뒤 `app/android/app/build/outputs/apk/offline/app-offline-unsigned.apk`를 만든다. Gradle의 Android 자산 병합은 `.gz`를 풀고 파일명을 바꾸므로, gzip 조각은 병합이 끝난 APK에 추가한다. 최종 APK에는 `assets/offline-models/manifest.json`과 `assets/offline-models/{identity,generalization}/<파일명>.part000.gz`가 들어간다. 아래 서명·검증 명령을 적용한 뒤 설치한다. 모델 준비 상태만 검사할 때는 같은 옵션으로 `:local-identity:verifyOfflineModels`를 실행한다.

## 같은 소스의 기본 APK에서 모델 포함 APK 만들기

기존 기본 APK가 있으면 Gradle 명령에 `-PlocalIdentityBaseApk=/build/app-without-models.apk`를 추가해 패키징부터 실행할 수 있다. 또는 아래 Python 명령으로 같은 패키징 단계를 직접 호출한다. 앱 코드와 네이티브 라이브러리는 같은 소스·대상 ABI로 빌드한 기본 APK에서 가져온다. 새 파일에는 기존 앱 서명을 제외한 구성 요소, 같은 소스의 모델 라이선스와 검증한 모델을 담는다.

저장소 루트에서 다음 명령을 실행한다. `zipalign`과 `apksigner`는 Android SDK Build Tools 36 이상에서 사용한다. 기존 앱 업데이트에는 그 앱과 동일한 서명 키를 사용한다. 서명 도구가 키 저장소 암호를 묻는다.

```sh
python app/modules/local-identity/android/package_offline_apk.py \
  --base-apk /build/app-without-models.apk \
  --models /build-assets/emotion-diary/offline-models \
  --output /build/app-full-unsigned.apk
zipalign -c -P 16 4 /build/app-full-unsigned.apk
apksigner sign --ks /keys/app.keystore --ks-key-alias app \
  --alignment-preserved true --lib-page-alignment 16384 \
  --v3-signing-enabled true --v4-signing-enabled false \
  --out /build/app-full.apk /build/app-full-unsigned.apk
apksigner verify --verbose --print-certs /build/app-full.apk
zipalign -c -P 16 4 /build/app-full.apk
```

도구는 전체 APK 크기와 중앙 디렉터리 위치가 ZIP32 범위를 벗어나면 실패한다. 네이티브 라이브러리는 원래 압축 방식을 유지하며, 압축하지 않은 라이브러리는 16 KiB 페이지에 맞춰 정렬한다.

## 배포 고지

Qwen은 Apache-2.0, E5와 KcELECTRA는 MIT 라이선스를 사용한다. NVIDIA Privasis-Cleaner 및 파생물은 NVIDIA 라이선스 3.3에 따라 비상업적 연구·평가 용도로만 사용할 수 있다. APK의 `assets/third-party/identity/`와 `assets/third-party/generalization/`에 모델 출처와 원문 라이선스를 포함한다. [Qwen 라이선스](https://huggingface.co/Qwen/Qwen3-1.7B/blob/main/LICENSE) · [KcELECTRA 라이선스](https://github.com/Beomi/KcELECTRA/blob/master/LICENSE) · [NVIDIA 모델](https://huggingface.co/nvidia/Privasis-Cleaner-4B)
