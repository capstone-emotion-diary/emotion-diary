# 시스템 구성

## 구성 기준

| 항목 | 구성 |
| --- | --- |
| 저장소 | capstone-emotion-diary/emotion-diary, 비공개, 하나의 저장소 |
| 코드 폴더 | app, backend, ai, docs |
| 브랜치 | main / develop / 기능 브랜치, 보호 규칙 없음 |
| 앱 | React Native + TypeScript + Expo, Node.js 24 LTS, npm |
| 서비스 | Java 21 + Spring Boot 3.5 + Gradle Groovy |
| AI | Python 3.11 + FastAPI + KoBERT |
| DB | PostgreSQL 17 + pgvector, Flyway로 변경 관리 |
| 리전·OS | 서울 ap-northeast-2, Ubuntu Server 24.04 LTS |
| 서비스 EC2 | t3.small, gp3 20GB, Nginx + Spring Boot + PostgreSQL |
| AI EC2 | t3.large, gp3 30GB, FastAPI + KoBERT 추론 |
| 실행 방식 | 각 EC2에서 Docker Compose |
| 학습 | 별도 GPU 환경에서 수행 |
| 예산 | 월 5만 원 목표 |

위 표는 시스템 설계 기준입니다.
예산 알림은 자동 비용 상한이 아닙니다. 두 서버의 가동 시간, 디스크, 공인 IP 등 비용을 함께 계산해야 합니다.

## 네트워크·배포 방침

- 앱은 서비스 EC2의 Nginx를 통해 Spring Boot에 접근합니다.
- 개발용 임시 주소는 공인 IP이며 Nginx 80에서 내부 Spring Boot 8080으로 전달합니다.
- HTTP 단계에서는 실제 비밀번호·개인 일기 대신 더미 데이터로 확인하고 실제 사용자 테스트 전 HTTPS를 적용합니다.
- FastAPI는 같은 VPC의 Spring Boot 서버에서 사설 IP로 접근합니다.
- PostgreSQL 포트는 외부에 공개하지 않습니다.
- main 검사 통과 후 변경된 서버만 자동 배포합니다. develop은 검사만 합니다.
- 공통 배포 설정이 바뀌면 관련 서버를 모두 배포해야 합니다.
- 앱 변경은 검사·빌드를 수행하고 앱 스토어 출시는 별도로 구성합니다.
- 중지한 AI 서버는 배포 전에 실행 상태 확인이 필요합니다.
