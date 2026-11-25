# 서울 개발 GPU 서버

1043 계정의 서울 EC2 `emotion-diary-seoul-gpu`는 GitHub의 `develop`을 따라갑니다.
`develop`의 CI가 성공하면 GitHub Actions가 전용 역할로 시드니의 비공개 S3 객체
`develop.bundle`을 갱신합니다. 번들에는 Git 이력과 검사한 커밋 번호가 들어갑니다.
서버는 부팅 후와 가동 중 5분마다 새 커밋을 확인하고 fast-forward로 반영합니다.
GitHub에서 서버를 자동으로 시작하지 않습니다.

서버에서 AWS Systems Manager로 접속한 뒤 아래 명령으로 코드 버전을 확인할 수 있습니다.

```sh
sudo systemctl start emotion-diary-git-sync
sudo -u diary-sync git -C /srv/emotion-diary/repository log -1 --oneline
```

동기화 스크립트는 `/usr/local/sbin/emotion-diary-git-sync`에,
서비스와 타이머는 `/etc/systemd/system`에 설치합니다.
서버는 인스턴스 역할로 해당 S3 객체를 읽습니다.
9101 계정 시드니 Bedrock 호출은 `/etc/emotion-diary/bedrock.env`의 역할 프로필을 사용합니다.
대화 실행 시 이 설정을 로드합니다. 관리형 프롬프트는 검증한 번호 버전에 고정합니다.
새 버전을 적용할 때는 Bedrock 동기화 실행의 artifact에서 ARN을 확인해
`CONVERSATION_BEDROCK_PROMPT_ARN`을 갱신합니다.
