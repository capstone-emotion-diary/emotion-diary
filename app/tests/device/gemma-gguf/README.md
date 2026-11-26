# Galaxy S26 한국어 LoRA 비교

동일한 Google Gemma 4 E2B Q4_0 GGUF를 S26의 Vulkan에서 한 번 로드하고 hoin1218의 한국어 SFT LoRA를 번갈아 적용한다. 두 조건에 같은 토큰·문법·출력 한도·후보를 제공한다. 앱은 모델을 기기에 직접 내려받아 SHA-256으로 확인한다. LoRA F16 파일은 테스트 APK의 자산이다. 실험 도중 개인 원문을 보내는 경로가 없다. [Google 공개 GGUF](https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf) · [한국어 LoRA와 학습 배경](https://huggingface.co/hoin1218/gemma-4-e2b-korean-sft)

이 테스트는 기존 앱에 들어 있는 llama.cpp의 Vulkan 라이브러리와 공개 C API를 사용한다. 테스트용 JNI에서 Gemma4, 삼성 Xclipse 및 실제 GPU에 놓인 가중치 용량을 확인한다. 한국어 어댑터를 붙일 때 원래 모델의 GGUF를 그대로 사용한다. 각 구간에서 공식 토크나이저로 미리 구한 토큰 ID 전부를 확인하고, 입력 직후의 로짓 벡터를 해싱해 어댑터가 실제 계산을 바꾸는지도 비교한다. 모델에 제공하는 자산에는 정답을 싣지 않는다.

## 실험 재현

Linux 호스트에서 Android ARM64 Vulkan용으로 검증된 프로젝트 Qwen 테스트 APK, 같은 llama.cpp 커밋 `c49edf0963a76d5e78b2a7278c9bd5b71d26c84f`의 헤더, NDK r27b, SDK 35 이상, Android 디버그 키를 사용한다. 호스트에 `ANDROID_NDK_ROOT`, `LLAMA_SRC`, `ANDROID_BUILD_TOOLS`, `ANDROID_JAR`, `DEBUG_KEYSTORE`를 지정한다. LoRA 변환 파일은 `2c1d63a1496669c9c903752c49381312185c9741defbf531c6d6ab53a8cd3dac`이어야 한다.

```sh
python app/tests/device/qwen-staged/prepare_retry.py ai/evaluation/pipeline-selection/identity-student/bundles.json.gz /tmp/gemma-retry.json
python app/tests/device/gemma-gguf/prepare.py "$GOOGLE_TOKENIZER_DIR" /tmp/fixtures.json ai/evaluation/pipeline-selection/native-timing-requests.json /tmp/gemma-retry.json
bash app/tests/device/gemma-gguf/build.sh "$QWEN_APK" "$KOREAN_F16_GGUF" /tmp/fixtures.json /tmp/S26-Korean.apk
adb -s SERIAL install -r -t /tmp/S26-Korean.apk
adb -s SERIAL shell am instrument -w -r -e repeats 1 org.emotiondiary.kogemmabench/org.emotiondiary.maskbench.KoreanJudge
adb -s SERIAL exec-out run-as org.emotiondiary.kogemmabench cat files/ko-gemma-report.json > result.json
python app/tests/device/gemma-gguf/summarize.py --source ai/evaluation/pipeline-selection/native-timing-requests.json --source /tmp/gemma-retry.json --apk /tmp/S26-Korean.apk --out scored.json result.json
```

첫 두 줄의 파일에는 한 명·세 명이 나오는 기본 사례와, 동명이인·대명사가 있는 별도 합성 사례 두 건이 들어 있다. 같은 문장에서 두 가지 모델 설정을 연달아 시험하고 다음 문장에서 순서를 바꾼다. 별도 산수 예열은 판정 결과에서 제외한다. `judgeMs`는 기기 안에서 원래 후보 ID와 출력 문법으로 한 번 판정하는 시간이다. 적은 수의 문장을 반복한 결과로 한국어 마스킹 전반의 정확도를 추정하기 어렵다.

## 모바일 실행 형식

hoin1218 배포본은 Transformers PEFT용 safetensors이며 랭크 16으로 attention과 MLP 모듈을 모두 학습했다. Kotlin LiteRT-LM 0.20.0은 대화에 LoRA 경로를 전달할 수 있지만, 이 API만으로 기존 E2B 가중치와 호환되는 어댑터가 만들어지지는 않는다. 같은 E2B의 기본 LiteRT 파일에 LoRA 입력이 없는 사례와 GPU용 파일에서 랭크 16이 거부된 Galaxy 실험이 보고돼 있다. GPU delegate 수정이 병합됐지만 해당 한국어 어댑터를 그 런타임에서 적용한 증거는 찾지 못했다. 이 비교에서는 Google Q4_0과 변환한 F16 LoRA를 같은 llama.cpp 바이너리에서 번갈아 구동했다. [배포자 설정](https://huggingface.co/hoin1218/gemma-4-e2b-korean-sft/blob/main/adapter_config.json) · [LiteRT-LM 0.20.0 Kotlin 설정](https://github.com/google-ai-edge/LiteRT-LM/blob/v0.20.0/kotlin/java/com/google/ai/edge/litertlm/Config.kt) · [기기 검증 기록](https://github.com/google-ai-edge/LiteRT-LM/issues/3173) · [Google의 delegate 변경](https://github.com/google-ai-edge/LiteRT-LM/pull/3497)
