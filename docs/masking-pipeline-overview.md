# 마스킹 파이프라인 구현 요약

개인정보가 나온 **위치**를 찾는 단계와, 여러 표현이 **같은 대상**을 가리키는지 판단하는
단계를 분리한다. E5는 기존 대상 후보를 검색하고 Qwen은 연결을 제안한다. 실제 토큰 발급,
치환과 저장은 코드가 수행한다. 원문 대응표와 대상 연결 추론은 로컬에 둔다.

```mermaid
flowchart TD
    A[원문과 사용자 scope] --> B[PERSON·ORG span 검증 / 전화·이메일 규칙]
    B --> C[E5로 같은 유형의 기존 대상 후보 검색]
    C --> D[Qwen: 기존 대상 / 앞선 멘션 / 새 대상 / 미확정]
    D --> E[코드로 ID·유형·근거·문맥 충돌 검증]
    E --> F[prepare: 로컬 계획 저장]
    F --> G{미확정이 남았는가?}
    G -->|예| H[호출자에게 확인 요청 / payload 발급 보류]
    H --> I[명시적 confirmation]
    G -->|아니오| J[finalize]
    I --> J
    J --> K[revision 재검사 / SQLite 트랜잭션]
    K --> L[토큰 재사용 또는 신규 발급 / 위치별 원문 snapshot]
    L --> M[뒤쪽 span부터 토큰으로 치환]
    M --> N[마스킹 payload만 서버에 전달]
    N --> O[허용 토큰 검사 후 로컬에서 응답 복원]
```

## 1. 개인정보 위치와 입력 경계

대상 유형은 PERSON, ORGANIZATION, PHONE, EMAIL이다. Android 대화 모듈은
`prepare(sessionId, requestId, text)`에서 원문을 받아 기기 안에서 이름과 기관을 자동 탐지한다.
전화·이메일 구간은 규칙으로 보호하고, 같은 코드 포인트 길이의 공백으로 채운 입력을
APK에 포함된 한국어 KoELECTRA FP32 모델에 넘긴다. 돌려받은 위치와 표면 문자열을 원문과
대조한 뒤 확인된 별칭과 일부 지칭 표현을 보완한다. 모델을 사용할 수 없거나 결과 검증에
실패하면 전송문 발급을 중단한다. 수동 검토용 위치를 제공하는 경로도 지원한다.
PC에서는 결합 탐지 옵션으로 같은 한국어 모델과 확장 연락처 규칙을 사용할 수 있다.

내부 span 위치는 유니코드 코드 포인트 기준이다. JS/Kotlin UTF-16과 이모지의 차이를
검사하며, 치환 과정에서 원문을 다시 생성하거나 모델에게 고쳐 쓰게 하지 않는다.

## 2. E5 후보 검색

현재 표현과 주변 문맥을 `query:`로, 저장한 대상의 대표 이름·설명·별칭·최근 관찰 문맥을
`passage:`로 임베딩한다. attention-mask mean pooling과 L2 정규화를 사용한다.
같은 사용자 scope와 같은 유형 안에서 코사인 유사도로 순위를 매긴다.

기본 후보 예산은 5개다. 이름·등록 별칭이 일치하는 후보를 예산 안에서 먼저 포함하고,
남은 자리를 의미 유사도로 채운다. 이름 일치도 바로 확정하지 않는다. 일치 후보가 예산보다
많으면 보류한다. 파생 벡터 캐시는 사용자·모델 identity·query/passage·내용으로 구분한다.

## 3. Qwen 제안과 코드 검증

Qwen에는 현재 원문, 멘션과 후보를 전달한다. 출력은 다음 네 행동으로 제한한다.

| 행동 | 의미 |
|---|---|
| `link_existing` | 해당 멘션의 후보 ID 선택 |
| `link_mention` | 같은 유형의 앞선 멘션과 연결 |
| `create_new` | 새로운 대상 그룹 제안 |
| `unresolved` | 근거 부족 또는 충돌로 보류 |

입력별 GBNF가 판정 수·순서·허용 ID·원문 인용을 제한한다. 이후 코드가 후보 밖 ID,
후방/교차 유형 참조, 누락·중복 판정, 원문에 없는 근거를 거부한다. 명시적인 다른 대상
단서와 충돌한 연결, 문맥 근거 없는 지칭, 짧은 별칭을 별개 신규 대상으로 쪼갠 제안도
보류한다. 이 검증으로 의미적 동일인 판정 정확도가 완전히 보장되는 것은 아니다.

PC는 루프백 llama-server를, Android는 같은 계약의 llama.cpp JNI를 사용한다.
Android E5는 ONNX Runtime과 SentencePiece로 실행하며 모든 모델 자산의 SHA-256을
로딩 전에 검사한다.

## 4. prepare와 finalize 분리

`prepare`는 원문을 포함한 로컬 계획과 파생 캐시만 저장한다. 대상·별칭·관찰·토큰은
아직 확정하지 않는다. 미확정이 있으면 `finalize`는 payload를 발급하지 않는다.
호출자가 명시적 confirmation을 전달할 수 있으며 확인 화면 자체는 구현 범위 밖이다.

`finalize`는 같은 대상의 기존 토큰을 재사용하고 새 그룹당 한 번만 발급한다. 대상,
별칭, 관찰 문맥, 위치별 원문 snapshot, 전송 payload를 함께 확정한다. 모델 판단은
`provisional`/`model_predicted`, 사용자 확인은 `confirmed`/`user_confirmed`로 구분한다.
`걔`, `그 사람`, `엄마` 같은 문맥 의존 표현을 영구 별칭으로 등록하지 않는다.

추론 중에는 SQLite 쓰기 잠금을 잡지 않는다. PC는 registry revision을 재검사하며,
Android는 entity revision과 SQLite CAS 트랜잭션을 사용한다. 메모리가 바뀐 오래된 계획은
새 요청으로 준비해야 한다. 실패 시 토큰·별칭·관찰을 함께 롤백하고, 완료된 동일 요청은
다시 실행해도 기존 payload를 반환한다.

## 5. 치환·전송·복원

아래 세 표현이 같은 새 대상으로 **확정되었다면** 토큰 하나를 공유한다.

```text
원문: 오늘 김민수를 만났고 민수와 밥을 먹었다. 걔가 계산했다.
치환: 오늘 [PERSON_001]를 만났고 [PERSON_001]와 밥을 먹었다. [PERSON_001]가 계산했다.
```

이는 위치 치환 예시이며 위 입력의 실제 모델 자동 확정을 보장하는 예시는 아니다.
조사와 일반 문장은 그대로 보존한다. 앞쪽 위치가 밀리지 않게 뒤쪽 span부터 치환한다.

서버에 전달할 payload는 버전·정책·요청 ID, `masked_text`, 유형과 토큰만 담은
`entity_refs`, `active_types`로 구성한다. 원문 이름·별칭·대응표·로컬 판정 계획을 보내지
않는다. `prepare` 결과에는 원문이 있으므로 서버 전송 객체로 사용하면 안 된다.

복원은 목적별로 구분한다.

- `roundtrip`: 요청 당시 위치별 snapshot으로 `김민수/민수/걔`를 각각 원래 표기로 복원한다.
- 응답 `restore`: 허용한 토큰만 현재 사용자 대응표의 대표 이름으로 복원한다. 알 수 없는
  토큰·허용하지 않은 토큰·잘못된 토큰 형식·생성된 미마스킹 연락처는 거부한다.

PC의 복원은 요청과 서버 검색 메타데이터를 검증해 허용 토큰을 정하고, Android는 호출자가
허용 토큰 목록을 넘긴다. 모델이 새로 만든 일반 고유명사를 모두 탐지하는 별도 NER를
응답 복원에 자동 실행하는 구조는 아니다.

## 구현 위치와 현재 경계

- PC: `ai/privmask/local.py`, `linking.py`, `retrieval.py`, `link_grammar.py`.
- Android 공통 흐름: `app/modules/local-identity/pipeline.ts`, `validation.ts`, `grammar.ts`.
- 네이티브 실행·저장: `NerRuntime.kt`, `E5Runtime.kt`, `QwenRuntime.kt`, `IdentityMemory.kt`, JNI C++.
- 실행 방법: [백그라운드 파이프라인](background-pipeline.md).
- 기기 검증 방법: [Android 실행 검증](android-device-validation.md).
- 스마트폰 없는 모델 속도 비교: [클라우드 CPU 벤치마크](model-speed-benchmark.md).

PC와 Android는 판정·전송 계약을 맞추지만 DB 파일을 자동 공유하지 않는다. Android SQLite는
사용자별 JSON 상태와 CAS를 사용하며 원문 이력 포함 16 MiB 제한이 있다. 사후 대상
병합·분리, 기기 간 동기화, 장기 저장 마이그레이션, 앱 종료 후 자동 실행은 후속 범위다.
