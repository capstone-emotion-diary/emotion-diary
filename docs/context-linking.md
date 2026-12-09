# 임베딩 후보 검색과 로컬 LLM 대상 연결: 1단계

## 실행 범위

정리된 원문 span → 로컬 E5 후보 검색 → 상위 N개와 현재 문맥을 로컬 Qwen에 전달 →
코드 검증 → 기존 대상 연결/신규 그룹 생성/미확정 → finalize에서 저장·치환한다.
기존 `strict` 동작은 유지하며 `prepare --link-context`를 명시할 때만 켠다.
원문·대응표·판정 프로필은 외부 서버로 보내지 않는다. 기존 마스킹 payload 계약은 같다.

PC Python CLI와 Android용 화면 없는 백그라운드 파이프라인을 제공한다. Android에도 E5 실행,
SQLite 대상 메모리·후보 검색·치환·복원을 추가했다. 화면은 요청 범위에서 제외한다.
실기 정확도·벡터 비교·RAM/발열 검증은 남아 있다. Python을 APK에서 실행하지 않는다.
호출 방법과 모델 준비의 최신 경계는 [백그라운드 파이프라인](background-pipeline.md)을 참고한다.

## 모델과 후보 검색

- 첫 평가 후보: Qwen3-1.7B Q4_K_M GGUF + llama.cpp, thinking 비활성화.
- 공식 고정 revision에는 Q8만 있다. Q4는 `scripts.quantize_identity_model`로 검증된 Q8을
  명시적으로 재양자화하며 출처와 출력 해시를 기록한다. 서버 alias는 `Qwen3-1.7B-Q4_K_M`이다.
- 서버 실행 파일·GGUF revision 및 SHA-256은 실행 환경에서 고정하고 기록한다.
  `--link-model-revision`은 캐시/판정 재현성용 기록이며 서버 파일의 해시를 원격 검증하지 않는다.
- 첨부 `embedding-alias-linker-source.zip`의 E5 query/passage, mean pooling + L2,
  SQLite 캐시와 코사인 검색 구조를 프로젝트 DB에 통합했다. 의존성 버전은 기존 프로젝트를 쓴다.
- 기본 N=5, 범위 1~10. 같은 유형만 검색한다. 정확 이름·등록 별칭 후보는 N개 예산 안에서
  우선 포함하고 나머지를 의미 유사도로 채운다. 별칭 후보가 N개를 넘으면 자동 확정을 보류한다.
  따라서 순수한 의미 유사도 top-N만 쓰는 방식과 구분된다. 정확 일치도 LLM 판단을 거친다.
- 대상 문맥이 바뀌면 캐시 키도 바뀐다. 임베딩 모델 identity·사용자 scope를 캐시에 포함한다.
- Android와 Python은 사용자·유형별로 이름이 언급된 문장과 이어지는 정정·선행사 문장을 원문 그대로 보관한다. 기존 관찰은 로컬 요청 ID와 언급 ID로 저장된 원문과 위치를 찾아 다시 구성한다. 이 관찰은 그 문장 전체가 특정인의 특성이라는 뜻은 아니다.
- 현재 문맥과 겹치는 단어 내 두 글자 조합 수로 해당 인물의 서로 다른 관찰을 추린다. 동점이면 최근 것을 우선한다. 대상당 최대 두 구절, 합계 200자까지 E5와 Qwen에 전달한다. 완전한 구절이 예산을 넘으면 생략한다. 선행사가 필요한 대명사는 최근 두 관찰만 참조한다.
- 각 구절을 이름·별칭과 함께 임베딩한 뒤 대상별 최고 유사도를 쓴다. 벡터는 필요할 때 만들고 같은 인코더·사용자·입력 문자열에서 재사용한다. 삭제된 관찰은 다음 검색에서 제외된다. 서로 다른 어휘로만 표현한 오래된 사건은 이 후보 압축에서 빠질 수 있다.
- 입력 예산은 대상 멘션 8개, 원문 2,200 코드 포인트, 직렬화 JSON 10,000자다.
  긴 입력은 오류로 멈추며 뒷부분을 버리거나 문서를 임의 분할하지 않는다. 실제 토큰 수는
  모델에 따라 달라지므로 llama.cpp context 용량과 함께 실기에서 조정해야 한다.
- 원문 스팬·조사 보정은 앞단에서 한다. 대명사·관계 호칭은 탐지기 또는 수동 검토로
  구간이 전달되면 다른 인물 언급과 함께 연결을 판단한다.

## PC에서 실행

기존 NER·E5 준비 및 로컬 llama-server 실행 후 `ai/`에서 실행한다.
모델이 없거나 실행에 실패하면 가짜 결과로 대체하지 않는다.

```powershell
python -m privmask --scope demo prepare --input runtime/input.json --ner-dir models/korean-pii-ner --ner-int8 --link-context --link-e5-dir models/multilingual-e5-small --link-top-k 5 --link-model-url http://127.0.0.1:8081/v1 --link-model Qwen3-1.7B-Q4_K_M --link-model-revision YOUR_GGUF_SHA256 --session-id diary-001 --out runtime/prepared.local-only.json
python -m privmask --scope demo finalize --request-id custom_001 --out runtime/request.json
python -m privmask --scope demo roundtrip --request-id custom_001
```

`pending`이 있으면 기존 confirmation JSON으로 확인해야 한다. 미확정을 자동으로 새 대상으로
저장하지 않는다. 사용자가 다른 요청에서 대상 메모리를 변경한 경우 새 request_id로 재준비한다.
`review`는 기존 수동 검토 경로이며 현재 context resolver 설정을 자동 승계하지 않는다.

## 저장·판정 경계

- prepare: 후보/판정 계획과 파생 벡터 캐시만 기록한다. 대상·별칭·관찰 메모리는 바꾸지 않는다.
- finalize: 기존 UUID/토큰을 재사용하거나 새 그룹당 한 번만 발급한다. 원문 뒤에서부터 치환하고
  원래 표기를 snapshot에 보존한다. 원문 roundtrip과 요청 재실행의 멱등성을 유지한다.
- `link_observations`: 멘션/세션/대상/관찰 문맥/판정 근거/모델 identity/수동 여부를 기록한다.
  모델의 인물 설명을 사실 프로필로 생성해 누적하지 않는다. 기존 label과 관찰 문맥을 사용한다.
- `model_predicted` 별칭과 `user_confirmed` 별칭을 구분한다. 모델의 기존 대상 선택으로
  provisional 대상을 사용자 confirmed로 승격하지 않는다.
- `걔`, `그 사람`, `엄마`, `우리 팀장` 같은 문맥 의존 표현은 영구 별칭으로 등록하지 않는다.
- LLM은 후보 ID 또는 앞선 멘션 ID만 제안한다. 후보 밖 ID, 교차 유형·순환/후방 참조,
  누락·중복 판정, 원문에 없는 evidence는 거부한다. evidence가 실제 원문의 일부라는 검사만으로
  동일 인물 판정의 의미적 정확성이 보장되는 것은 아니다.
- DB 쓰기는 트랜잭션으로 처리한다. 추론 중 DB 쓰기 잠금을 잡지 않고 revision을 재검사한다.
- 과거 토큰의 병합·분리와 서버 동기화는 이 단계에 포함하지 않는다. 관찰 기록을 기반으로 확장한다.

## 검증

모델 없는 결정·저장 경계 테스트:

```powershell
python -m unittest discover -s tests -p test_context_linking.py -v
```

정답 span을 사용하는 실제 E5 + 로컬 LLM 평가(원문 포함 결과이므로 runtime에 보관):

```powershell
python -m scripts.evaluate_linking --e5-dir models/multilingual-e5-small --model Qwen3-1.7B-Q4_K_M --model-revision YOUR_GGUF_SHA256 --top-k 5 --out runtime/linking-evaluation.local-only.json
```

이는 실제 실행 시 정확도·처리 시간을 기록하는 도구다. 모델 없이 통과한 단위 테스트와
구분한다. NER 정확도·모바일 RAM·발열·실기 지연은 측정하지 않는다.

## Android 다음 단계의 실행 계약

1. E5의 `embed`/`embed_query`를 ONNX Runtime Android 네이티브 실행으로 구현한다.
   현재 기본 `model_qint8_avx512_vnni.onnx`는 PC용으로, ARM 성능/호환성이 검증되지 않았다.
   ARM용 검증 파일은 manifest 해시와 일치시킨 뒤 `--link-e5-file`에 지정할 수 있다.
2. `LocalLinkJudge.decide(bundle)`의 JSON 계약을 llama.cpp JNI로 구현한다. 모바일 앱에서
   PC HTTP 서버에 의존하지 않고 동일한 SYSTEM·schema·thinking 비활성화를 적용한다.
3. 앱 내부 SQLite에서 같은 사용자 분리, 트랜잭션, 토큰 할당, 원문 오프셋을 유지한다.
   Python은 코드 포인트, Kotlin/JS는 UTF-16이므로 이모지 포함 오프셋 변환을 검증해야 한다.
4. React Native 네이티브 모듈은 Expo 개발 빌드로 연결한다. 모델은 수명 주기 동안 재사용하고
   추론은 UI 스레드 밖에서 직렬화한다. NER/E5/LLM 동시 메모리와 취소·해제를 측정한다.
5. 동일 정답 사례로 Qwen3 0.6B/1.7B, N=3/5, Q4 양자화를 비교한다. 파일 크기를 실행 RAM으로
   간주하지 않는다. 결과를 보고 기본 모델과 허용 입력 예산을 확정한다.

## Android 후속 구현

로컬 Qwen JNI 모듈과 TypeScript 판정 검증을 추가했다. 전체 앱 마스킹 연결과 실제 기기
검증은 아직 남아 있다. 현재 범위와 실행 계약은 [Android 런타임](android-identity-runtime.md)을 참고한다.
