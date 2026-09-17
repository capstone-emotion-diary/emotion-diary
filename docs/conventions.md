# 개발 규칙

## 협업 흐름

1. develop에서 최신 코드를 받습니다.
2. feat/diary-write처럼 기능 브랜치를 만듭니다. 오류 수정에는 fix/설명을 사용할 수 있습니다.
3. 한 작업 단위로 커밋합니다.
4. develop 대상 PR을 만들고 팀원이 변경과 검사 결과를 확인한 뒤 병합합니다.
5. 통합 검증 후 develop에서 main으로 PR을 올립니다.

브랜치 보호와 필수 승인 기능은 사용하지 않습니다.

## 커밋

형식: `유형: 한글 설명`

| 유형 | 용도 |
| --- | --- |
| feat | 기능 추가 |
| fix | 오류 수정 |
| refactor | 기능 변화 없이 코드 개선 |
| docs | 문서 변경 |
| style | 포맷·들여쓰기 변경 |
| test | 테스트 추가·수정 |
| chore | 환경·설정 변경 |

## 코드 언어 및 도구

- 변수·함수·클래스 이름은 영어, 주석·문서는 한글로 작성합니다.
- Java/TypeScript 변수·함수는 camelCase, Python 변수·함수는 snake_case를 사용합니다.
- 클래스·React 컴포넌트는 PascalCase를 사용합니다.
- TypeScript: ESLint + Prettier. 타입 검사는 TypeScript 컴파일러로 별도 실행합니다.
- Java: Spotless + Google Java Format. 포맷터 결과를 기준으로 합니다.
- Python: Ruff 검사 및 포맷. 사용하지 않는 import와 정렬도 검사합니다.
- 패키지 설치 결과는 lock 파일 또는 버전이 고정된 의존성 파일로 공유합니다.

## 파일 관리

- 앱·서버 비밀값, .env, 개인키, 실제 사용자 일기, 학습 원본, 모델 가중치는 커밋하지 않습니다.
- 설정 예시는 실제 비밀값 없는 .env.example로 공유합니다.
- Gradle Wrapper의 JAR·스크립트와 npm package-lock.json은 커밋합니다.
- 모델 예측과 사용자 수정 결과는 구분해서 저장하도록 구현합니다.
