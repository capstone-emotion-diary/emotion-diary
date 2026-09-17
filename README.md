# Emotion Diary

일기를 분석해 감정을 기록하고 시각화하는 캡스톤 모바일 앱입니다.

## 기술 구성

| 영역 | 구성 |
| --- | --- |
| 앱 | React Native, TypeScript, Expo, Node.js 24 LTS, npm |
| 서비스 서버 | Java 21, Spring Boot 3.5, Gradle 8.x (Groovy) |
| AI 서버 | Python 3.11, FastAPI, KoBERT 파인튜닝 |
| DB | PostgreSQL 17 + pgvector, Flyway |
| 배포 | Ubuntu Server 24.04 LTS, Docker Compose, EC2 2대 |
| 품질 도구 | ESLint + Prettier / Spotless / Ruff |

정확한 백엔드 버전은 `backend/build.gradle`과 Gradle Wrapper 설정을 기준으로 합니다.

## 폴더

| 경로 | 역할 |
| --- | --- |
| `app/` | 모바일 앱 |
| `backend/` | 서비스 API 및 DB 접근 |
| `ai/` | 감정 분석 API 및 모델 |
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
- [백엔드 실행](backend/README.md)
- [AI 서버 실행](ai/README.md)
- [로컬 DB 실행](docs/local-db.md)
