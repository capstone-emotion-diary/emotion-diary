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

## 패키지 관리

Expo 관련 패키지는 `npx expo install 패키지명`으로 SDK와 호환되는 버전을 설치합니다.
패키지를 변경하면 `package.json`과 `package-lock.json`을 함께 커밋합니다.

앱은 Spring Boot API를 호출합니다. DB·AI 서버의 비밀값은 앱에 포함하지 않습니다.

참고: [Expo 프로젝트 생성](https://docs.expo.dev/more/create-expo/), [ESLint·Prettier 설정](https://docs.expo.dev/guides/using-eslint/)

## 로컬 대상 연결 네이티브 모듈

`modules/local-identity`는 Android 개발 빌드용 Qwen3 JNI 모듈입니다. Expo Go에서는 실행되지 않습니다.
현재 일기 화면·E5 검색·SQLite 마스킹 연결은 후속이며, [실행 계약과 제한](../docs/android-identity-runtime.md)을 참고합니다.

### Android 대화 전송 설정

Android 개발 빌드에 기존 기기 모델을 설치하고 앱 전용 `noBackupFilesDir/conversation-client.json`에 서버 연결 설정을 배치한다. 이 파일은 앱 번들이나 Git에 포함하지 않는다. `server`는 대화 API의 HTTPS origin, `token`은 해당 서버가 발급한 bearer token, `scope`는 사용자별 기기 대응표 키다. `models`에는 설치한 모델 manifest의 `qwenFilename`, `qwenSha256`, `embeddingHashes`를 넣는다([모델 설치와 해시 형식](../docs/background-pipeline.md)). Expo Go에는 이 Android 네이티브 모듈이 없어 메시지를 전송할 수 없다.
