# Emotion Diary

개인정보를 로컬에서 치환하고 과거 기록을 연결하는 일기 앱 캡스톤 프로젝트입니다.
현재 로컬 마스킹 CLI, 치환 기록 메모리 API, 현재 세션의 대화를 이어가는 API를 구현했습니다.
모바일 화면 연결과 Android 실기는 후속 작업입니다.

## 기술 구성

| 영역 | 구성 |
| --- | --- |
| 앱 | React Native, TypeScript, Expo, Node.js 24 LTS, npm |
| 서비스 서버 | Java 21, Spring Boot 3.5, Gradle 8.x (Groovy) |
| AI 서버 | Python 3.11, FastAPI, Qwen 응답, 선택적 E5 임베딩 |
| 로컬 개인정보 처리 | Python CLI, Qwen 또는 NER, SQLite 대응표 |
| DB | PostgreSQL 17·Flyway(서비스), SQLite 벡터 저장(개인정보 프로토타입) |
| 배포 | Ubuntu Server 24.04 LTS, Docker Compose, EC2 2대 |
| 품질 도구 | ESLint + Prettier / Spotless / Ruff |

정확한 백엔드 버전은 `backend/build.gradle`과 Gradle Wrapper 설정을 기준으로 합니다.

## 폴더

| 경로 | 역할 |
| --- | --- |
| `app/` | 모바일 앱 |
| `backend/` | 서비스 API 및 DB 접근 |
| `ai/` | 로컬 마스킹 패키지, 메모리 API, 실제 모델 시연 도구 |
| `docs/` | 개발 규칙, 시스템 구성 |

## 협업

- `main`: 배포·시연 기준 브랜치
- `develop`: 기능 통합 브랜치, 현재 기본 브랜치
- `feat/기능명`: develop에서 생성하고 PR로 develop에 반영
- 검증 후 develop에서 main으로 PR을 올립니다.
- 브랜치 보호와 필수 승인 설정은 사용하지 않습니다.
- 커밋: `유형: 한글 설명`, 예: `feat: 일기 작성 기능 추가`

## 문서

- [개발 규칙](docs/conventions.md)
- [시스템 구성](docs/setup.md)
- [앱 개발 환경](app/README.md)
- [Android 시연·배포용 APK에 모델 9개 포함하기](docs/android-offline-model-build.md) — 단위 테스트용 기본 빌드와 달리 기기에 필요한 전체 모델을 담습니다.
- [백엔드 실행](backend/README.md)
- [AI 서버 실행](ai/README.md)
- [로컬 DB 실행](docs/local-db.md)
- [개인정보 마스킹 실행·통신 계약](docs/privacy-masking.md)
- [현재 대화 이어가기와 외부 LLM 연결](docs/conversation.md)
