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

앱은 Spring Boot API를 호출합니다. DB·AI 서버의 비밀값은 앱에 포함하지 않습니다.

참고: [Expo 프로젝트 생성](https://docs.expo.dev/more/create-expo/), [ESLint·Prettier 설정](https://docs.expo.dev/guides/using-eslint/)

## 로컬 대상 연결 네이티브 모듈

`modules/local-identity`는 Android 개발 빌드용 Qwen3 JNI 모듈입니다. Expo Go에서는 실행되지 않습니다.
Android 개발 빌드의 새 대화는 선택한 방식으로 서버 세션을 만들고, 기기에서 가림을 확정한 문장을 전송합니다. 답변 속 인물 표기는 같은 기기의 대응표로 복원합니다. 개발용 웹 화면에서는 서버 전송 없이 가림과 화면 동작을 미리 볼 수 있습니다.

### Android 개발 서버 연결

1. ARM64 기기에 `com.capstone.emotiondiary` 개발 빌드를 설치합니다. [모델 내보내기](../docs/background-pipeline.md)로 `ai/runtime/android-models/`에 모델 파일과 `manifest.json`을 준비합니다.
2. [대화 서버 실행 절차](../docs/conversation.md)에 따라 개발 서버를 시작합니다. Spring 계정 서버도 함께 실행합니다. Android 계정 로그인은 Spring이 발급한 액세스 토큰으로 AI 서버에 연결합니다. 개발용 시연 모드는 별도의 `CONVERSATION_SERVER_TOKEN`과 `CONVERSATION_SERVER_SCOPE`를 사용합니다. 관리형 Bedrock 프롬프트를 쓰는 서버는 세 방식에 해당하는 프롬프트를 구성해야 합니다.
3. PC에서 실행한 서버가 포트 8000을 사용한다면 아래 명령을 `ai/`에서 실행합니다. 설정 도구는 검증된 모델과 연결 설정을 기기의 개발 앱 전용 공간에 설치합니다. 토큰은 앱 번들에 포함되지 않습니다.

```sh
adb reverse tcp:8080 tcp:8080
adb reverse tcp:8000 tcp:8000
python -m scripts.configure_android_conversation
```

Bedrock 시연 게이트웨이용 APK는 빌드 환경에서 `EXPO_PUBLIC_AI_ROUTE=bedrock`을 지정한다. 이 빌드는 로그인한 계정의 AI 요청을 같은 서버의 `/bedrock/v1/` 경로로 보낸다. 게이트웨이가 별도 포트에서 실행 중이면 기기의 8000번 포트를 그 포트에 연결한다. 시연 PC가 실행하는 게이트웨이에서 AWS 인증을 관리한다.

인터넷에서 모델을 받는 시연 APK에는 `EXPO_PUBLIC_MODEL_TICKETS=1`도 설정한다. 사용자가 모델 그룹의 다운로드를 누르면 앱이 계정 인증으로 `POST /api/device-models/v1/tickets`를 호출한다. 서버가 발급한 임시 티켓으로 같은 서버에서 선택한 그룹의 파일 조각을 받는다. 티켓이 만료되면 **다시 시도**를 눌러 새 티켓을 발급받고 기기에서 검증이 끝난 조각부터 이어받는다.

다른 환경에서는 `--service-server`에 Spring 주소, `--server`에 AI 서버 주소를 지정합니다. Expo의 `EXPO_PUBLIC_API_URL`과 `EXPO_PUBLIC_AI_URL`은 각 주소를 재정의합니다. 여러 기기가 연결되어 있으면 `adb -s SERIAL reverse …`와 `--serial SERIAL`로 같은 기기를 선택합니다. 앱을 다시 실행한 뒤 **새 대화 시작**에서 방식을 고릅니다. 회원가입·로그인 뒤 기기에는 갱신 토큰을 OS 보안 저장소에 보관하고, 앱 재시작 시 Spring에서 새 액세스 토큰을 발급받습니다. 로그아웃하면 해당 갱신 세션을 폐기합니다. 웹은 새로고침하면 다시 로그인합니다. Android는 계정별 로컬 저장소에 개인정보 대응표와 메시지를 보관합니다.

한시적으로 운영하는 APK는 `EXPO_PUBLIC_DEMO_END_UTC`에 ISO 8601 종료 시각을 지정할 수 있다. 종료 후에는 앱이 해당 주소로 새로운 로그인 정보와 인증된 요청을 보내지 않는다.
