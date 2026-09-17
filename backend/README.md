# 서비스 서버

- Java 21 / Spring Boot 3.5.16
- Gradle Wrapper 8.14.3 / Groovy
- 기본 패키지: com.capstone.emotiondiary

backend 폴더에서 실행합니다.

```bash
./gradlew spotlessApply
./gradlew spotlessCheck test bootJar
./gradlew bootRun
```

Windows PowerShell에서는 ./gradlew 대신 .\gradlew.bat를 사용합니다.

기능별 패키지는 auth, user, diary, emotion, common입니다. 각 패키지 안에서 필요한 controller, service, repository, dto, entity를 추가합니다.

DB는 서비스 EC2에서 Spring Boot와 별도 컨테이너로 실행하고, AI 서버는 별도 EC2에 배포합니다.
