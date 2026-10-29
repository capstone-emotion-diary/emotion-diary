# Android 백그라운드 대상 연결 런타임

전체 호출 방법은 [백그라운드 파이프라인](background-pipeline.md)을 참고한다.
화면·파일 선택기는 구현 범위에서 제외하며, 모델 배치와 앞단의 검증된 span 공급은 호출자가 담당한다.

## 구현

- Qwen3: llama.cpp b11879 고정 커밋 `c49edf0963a76d5e78b2a7278c9bd5b71d26c84f`, ARM64 CPU,
  2개 스레드, context 4096, 출력 768 토큰, thinking 비활성화.
- E5: ONNX Runtime Android 1.23.2 CPU, SentencePiece 0.2.1, HF Unigram ID·점수 및
  Precompiled 문자 정규화 보존, query/passage 접두사, mask mean pooling + L2.
  >=512 토큰은 자르지 않고 거부한다. ARM 전용 파일이 없는 고정 revision에서는 범용
  `model.onnx`를 사용하며 ARM 최적화 성능을 보장하지 않는다.
- 입력별 GBNF로 멘션별 판정 수·후보 ID·앞선 멘션 ID·원문 인용을 제한한다.
  TypeScript에서 유형·근거·별칭 충돌·명시적 새 대상 단서·지칭의 문맥 근거를 다시 검증한다.
- 사용자별 SQLite 메모리, 캐시, 원문 snapshot, 동일 대상 토큰 재사용, 신규 그룹당 1회 발급,
  미확정 보류, 사용자 확인 API, 치환·왕복 복원·허용 토큰에 한정한 응답 복원.
- 추론은 DB 잠금 밖에서 실행하고 CAS 트랜잭션으로 확정한다. 다른 확정이 먼저 이루어지면
  오래된 계획은 거부한다. 같은 요청 ID의 재전송은 기존 결과를 반환한다.
- 모든 모델 파일은 앱 내부 `files/identity-models/`에 배치하고 로딩 전에 SHA-256을 검증한다.
  원문은 기기 밖 추론 서버로 전송하지 않는다. DB는 `noBackupFilesDir`에 저장한다.
- Qwen 취소·120초 제한·해제, E5 직렬 실행·해제와 모듈 종료 정리를 제공한다.
  모델을 교체하면 이전 파이프라인 인스턴스는 추론을 계속할 수 없다.
- Python 코드 포인트 오프셋과 JS/Kotlin UTF-16 차이를 이모지 테스트로 확인한다.

## 빌드

`app/`에서 `npm ci`, `npx expo prebuild --platform android --no-install`,
`npx expo run:android`로 개발 빌드를 만든다. Expo Go에서는 사용할 수 없다.
모델 가중치는 저장소/APK에 넣지 않는다. 화면 구현은 필요하지 않으며
`openBackgroundPipeline`을 호출하는 계층에서 기존 화면 또는 작업에 연결할 수 있다.

## 검증 경계

PC HF와 내보낸 SentencePiece 자산은 한글 자모·이모지·공백을 포함한 16개 토큰 ID 사례로
비교한다. PC의 Python/TypeScript 테스트, CI의 Android ARM64 컴파일, 실제 기기의 실행은
서로 다른 검증이다. 실제 Android의 ICU 버전별 토큰 ID/벡터 비교, NER+E5+Qwen 동시 RAM,
지연·발열·취소 성능은 실기에서 추가 측정해야 한다. 짧은 합성 평가 통과를 일반 한국어
동일인 판정 정확도로 간주하지 않는다.

토큰·벡터 비교, SQLite 영속성 및 Qwen 취소·재로드를 실행하는 네이티브 테스트와 ADB
도구는 [Android 기기 검증](android-device-validation.md)을 참고한다. 테스트 APK 컴파일과
실제 기기 실행 결과는 분리해서 기록한다.

사후 병합·분리와 서버 대표 ID 동기화는 기존 전송 계약 밖의 후속 범위다.
이미 서버에 저장한 토큰을 자동 재작성하지 않는다. 현재 SQLite JSON 상태는 사용자당
16 MiB에서 명시적으로 중단하며, 대규모 장기 보관은 별도 마이그레이션이 필요하다.
