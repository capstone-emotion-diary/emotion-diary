# 모바일 앱

React Native + TypeScript + Expo를 사용합니다. Node.js 24 LTS와 npm 11을 사용합니다.
패키지 버전은 `package.json`과 `package-lock.json`을 기준으로 합니다.

## 설치 및 실행

저장소의 `app` 폴더에서 실행합니다.

```bash
npm ci
npm start
```

휴대폰에는 프로젝트의 Expo SDK를 지원하는 Expo Go를 설치하고, 컴퓨터와 같은 네트워크에서 QR 코드를 스캔합니다.
Android 에뮬레이터는 Android Studio에서 먼저 실행한 뒤 `npm run android`로 연결합니다.
iOS 시뮬레이터는 macOS와 Xcode가 필요하며 `npm run ios`로 연결합니다.

## 코드 검사

```bash
npm run check
```

| 명령                   | 용도                              |
| ---------------------- | --------------------------------- |
| `npm run lint`         | ESLint 코드 검사                  |
| `npm run typecheck`    | TypeScript 타입 검사              |
| `npm run format:check` | Prettier 형식 검사                |
| `npm run format`       | 코드 형식 자동 정리               |
| `npm run lint:fix`     | 자동 수정 가능한 ESLint 문제 정리 |

브라우저에서 작성 취소와 다시 보내기를 확인하려면 `npx playwright install chromium`으로 테스트 브라우저를 설치합니다. `npm start -- --web`으로 앱을 실행한 뒤 별도 터미널에서 `npm run test:message-review`를 실행하세요. 다른 포트를 쓰면 `EMOTION_DIARY_WEB_URL`에 앱 주소를 지정합니다.

## 패키지 관리

Expo 관련 패키지는 `npx expo install 패키지명`으로 SDK와 호환되는 버전을 설치합니다.
패키지를 변경하면 `package.json`과 `package-lock.json`을 함께 커밋합니다.

실시간 대화와 일기는 AI 서비스의 대화 API를 호출합니다. LLM 공급자 인증 정보는 서버에서 사용합니다.

참고: [Expo 프로젝트 생성](https://docs.expo.dev/more/create-expo/), [ESLint·Prettier 설정](https://docs.expo.dev/guides/using-eslint/)

## PC 녹화용 웹 보기

브라우저의 녹화용 화면에서는 [PC 대화 시연 절차](../docs/conversation.md#pc-발표에서-같은-턴-확인하기)에서 만든 JSON 파일을 열 수 있습니다. `npm start -- --web`으로 실행하고 브라우저 주소 끝에 `?demo=1`을 붙입니다. **시연 화면 열기**를 누르고 **PC 대화 이력 열기**에서 파일을 선택하면 실제 전송문과 AI 답변이 보입니다. 확정 일기가 포함된 파일에는 **완성한 일기 보기** 버튼이 표시됩니다.

## 로그인과 일기 기록

앱에서 회원가입한 뒤 같은 계정으로 다시 로그인하면 그 계정에 저장된 확정 일기가 열립니다. 달력에서 날짜를 누르면 그날의 모든 일기를 볼 수 있습니다. 원래 작성한 Android 기기는 기기에 보관한 대응표로 목록과 상세의 이름을 표시합니다. 모든 보호 표기를 복원하면 확정한 일기의 제목과 본문도 수정할 수 있습니다.

PC에서 작성한 일기를 브라우저로 읽을 때는 **설정 → 로그인·계정 → 대응표 파일 가져오기**에서 해당 계정의 PC 대응표를 한 번 선택하세요. 이후 같은 브라우저에서 같은 계정으로 로그인하면 등록된 사람과 기관의 이름이 표시됩니다. 파일은 브라우저에서 직접 읽으며 서버와 주고받는 일기에는 보호 표기가 유지됩니다. 공용 PC에서는 같은 화면의 **이 브라우저에서 대응표 지우기**로 저장한 대응표를 지울 수 있습니다.

대응표는 일기를 작성한 PC의 `ai` 폴더에서 아래 명령으로 만듭니다. `--db`에는 해당 계정으로 대화할 때 사용한 로컬 SQLite 파일을 지정하고, `--out`에는 웹에 공개되지 않는 새 파일 경로를 지정합니다. 실행 중에 계정 이메일과 비밀번호를 입력합니다.

```sh
python -m scripts.export_diary_identity --db runtime/pc-client.sqlite3 --server http://127.0.0.1:8000 --out runtime/diary-identity.local-only.json
```

웹이나 iOS에서 로그인하려면 Expo 실행 전에 `EXPO_PUBLIC_API_URL`에 대화 서버 주소를 지정합니다. 브라우저의 주소가 서버와 다르면 FastAPI의 `AUTH_ALLOWED_ORIGINS`에 웹 화면이 열린 주소를 넣습니다. Compose도 이 값을 전달합니다. Android는 별도 주소를 지정하지 않으면 앱 전용 설정의 서버 주소를 사용합니다.

## Android 실시간 대화·일기 시연

Android에서는 기기의 이름·기관 탐지와 연락처 마스킹을 거친 뒤 AI 대화 서버에 요청을 보냅니다. 답변과 일기에서 실제 이름을 복원할 때는 기기의 대응표를 사용합니다. 이 경로는 Android 개발 빌드와 별도로 준비한 모델 파일이 필요합니다.

1. `app`에서 `npm ci`와 `npx expo run:android`를 실행합니다. 연결된 기기에 `com.capstone.emotiondiary` 개발 빌드가 설치됩니다. Windows에서 Vulkan 빌드 도구가 없으면 같은 터미널에서 `$env:ORG_GRADLE_PROJECT_localIdentityVulkan = 'false'`를 먼저 설정해 CPU 빌드를 사용합니다. 경로 길이 오류가 발생하면 짧은 경로에 둔 프로젝트 사본에서 Android 빌드를 실행합니다.
2. [Android 모델 내보내기](../docs/background-pipeline.md#실제-모델-자산) 절차로 `qwen.gguf`, `e5.onnx`, `e5-normalizer.model`, `e5-tokenizer.model`과 SHA-256 manifest를 준비합니다.
3. 아래 형식으로 `.expo/conversation-client.json`을 만들고, 모델 manifest의 해시 값을 사용합니다. 실제 계정으로 로그인하면 서버가 발급한 계정 토큰으로 대화합니다. PC에서 서버를 실행하면 `adb reverse tcp:8000 tcp:8000`으로 기기에서 PC 서버에 접근할 수 있습니다. 원격 서버는 HTTPS 주소를 사용합니다.

```json
{
  "server": "http://127.0.0.1:8000",
  "models": {
    "qwenFilename": "qwen.gguf",
    "qwenSha256": "<qwen.gguf SHA-256>",
    "embeddingHashes": {
      "e5.onnx": "<SHA-256>",
      "e5-normalizer.model": "<SHA-256>",
      "e5-tokenizer.model": "<SHA-256>"
    }
  }
}
```

4. 앱 전용 폴더에 설정과 모델을 복사한 후 앱을 다시 시작합니다. 아래 예시는 모델 디렉터리를 `android-models`로 준비한 Bash 셸에서 실행합니다.

```bash
adb shell run-as com.capstone.emotiondiary mkdir -p no_backup files/identity-models
adb shell -T "run-as com.capstone.emotiondiary sh -c 'cat > no_backup/conversation-client.json'" < .expo/conversation-client.json
for file in qwen.gguf e5.onnx e5-normalizer.model e5-tokenizer.model; do
  adb shell -T "run-as com.capstone.emotiondiary sh -c 'cat > files/identity-models/$file'" < "android-models/$file"
done
```

5. 회원가입하거나 기존 계정으로 로그인하면 일기 목록이 열립니다. **일기 작성**을 누르고 대화 방식을 선택합니다. 개인정보를 가린 말풍선의 **보낸 내용 보기**에서 실제 전송문을 확인할 수 있습니다. AI 답변은 검증 후 말풍선에 조금씩 나타납니다.
6. **일기 완성**을 눌러 초안을 만들고 검토하거나 수정한 뒤 **일기 확정**을 누릅니다. 저장과 대화 종료가 완료되면 일기 목록으로 돌아갑니다. 대화 종료만 실패하면 일기 화면에서 **대화 마치기**를 다시 누를 수 있습니다.
7. 과거 기록을 참고하는 대화는 같은 기기와 서버에서 기억 검색을 켜고 실행합니다. [대화 기억 설정](../docs/conversation-memory.md)을 적용하고 일기를 한 편 확정한 후, **일기 작성**으로 새 대화를 열어 그 기록에 관한 구체적인 내용을 물어봅니다. 서버가 기록을 찾으면 답변 말풍선에 **이전 기록 참고**가 표시됩니다.
