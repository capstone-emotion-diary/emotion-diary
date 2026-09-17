# 모바일 앱

React Native + TypeScript + Expo를 사용합니다.
Node.js 24 LTS와 npm으로 개발 환경을 통일합니다.

Expo 안정 버전과 해당 버전이 지원하는 React Native 조합을 사용하고, package-lock.json을 커밋합니다.

- ESLint: 코드 검사. TypeScript 타입 검사는 별도로 tsc --noEmit을 실행합니다.
- Prettier: 코드 형식 통일.
- 앱은 Spring Boot만 호출합니다. DB·AI 서버 비밀값은 앱에 포함하지 않습니다.
