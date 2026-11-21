# #16·#18 검색 개선 최종 변경

## 동작

- 관련 단어의 일치를 필수로 요구하던 topic_overlap 선행 필터를 제거했다. 기존 E5 + terms() 순위 결합과 사용자·대응표·복원 권한·기억 정책은 유지한다.
- 일기 확정, 대화 종료 및 기억 수정 후 원문 트랜잭션 밖에서 임베딩을 생성한다. 실패해도 저장한 일기를 버리지 않고 pending으로 남기며 검색 시 누락 벡터를 보충한다. 별도 재시도 작업자는 없다.
- SQLite 벡터 캐시는 기본적으로 체크섬·차원·형식 검사를 포함한 float64 이진 형식을 사용한다. 환경변수 CONVERSATION_MEMORY_SQLITE_BINARY=false로 기존 JSON 경로를 선택한다. PostgreSQL pgvector 경로와 기억 기능 활성화 기본값은 바꾸지 않는다.
- 원문에서 재생성할 수 있는 손상 벡터는 캐시 미스로 처리한다. 기존 JSON은 자동 삭제하지 않는다. 전환은 앱을 멈춘 상태에서 전수 검사 후 별도 파일로 수행한다.
- 서버 LLM 지침에는 과거 기억의 선택적 활용과 근거 없는 원인 추정을 피하는 정책을 포함한다. 실제 배포 서버 LLM 연결 검증은 후속 작업이다.

## 측정

보호 기능 포함 캐시를 같은 합성 데이터와 각 4개 질의로 비교했다. 모델 로딩을 제외한 검색 중앙값이다.

|사용자 기록 수|실제 비교 벡터|JSON|이진|
|---:|---:|---:|---:|
|1천|990|0.195초|0.093초|
|1만|9,900|2.00초|1.03초|
|10만|99,000|20.68초|10.41초|

12개 질의 모두 결과 ID·상태·후보 수가 같았다. JSON에서 이진으로 100,990개 벡터의 숫자 정밀도 전수 검사도 통과했다. 10만 건 RAM은 양쪽 약 2GB로 큰 차이가 없다. 합성 32개 문장의 반복이며 실제 다양한 일기의 recall 평가로 해석하지 않는다.

실제 ConversationRuntime 환경 설정·서비스 조립·dispatch 경로에서 1천 건 배경 데이터로 검색 포함 turn 12회, 새 일기 확정·저장 10회, 수정·삭제·제외·새 프로세스 재시작을 확인했다. JSON 약 244ms, 이진 약 145ms였다. 외부 LLM 응답만 고정 테스트 응답으로 대체했고 HTTP·UI 시간은 포함하지 않았다. 확정 일기의 원발언 수정 시 기존 검토 완료 일기를 무효화하는 정책도 유지한다.

별도 1천 건 순차 기억 수정은 오류 0건, API 중앙값 약 64ms, 전체 API 시간 약 67초였다. 이전 벡터 제거·현재 벡터 생성·무관한 기록 보존·DB 무결성 확인을 통과했다.

기존 대상 프로필 CandidateRetriever는 100/1천/1만 프로필에서 약 97ms/1.02초/10.66초로 서버 일기 수와 별도로 측정했다. 8개 동일 프로필 문장을 반복한 조건이다. 다중 사용자 전체 101,000건 중 요청 사용자 1,000건만 속한 경우 약 0.19초였다. 후보 수가 줄어든 결과를 최적화 성과와 혼동하지 않는다.

캐시 전체 누락 첫 검색은 1천 건 약 5.33초, 1만 건 약 53.34초였다. 저장 시 미리 임베딩하면 새 일기 100개 추가 후 첫 검색은 약 225ms, 검색 시 임베딩 방식은 약 701ms였다. 비용이 저장 시점으로 이동한다. 재시작 후 기존 문서 임베딩은 0회였다.

## ANN 선택

ANN은 적용하지 않았다. 측정한 주 병목은 JSON 캐시 읽기·복원이며 이진화로 먼저 줄였다. 벡터 검색의 비교·정렬을 근사화하지 않아 기존 exact 점수 계산을 유지한다. ANN recall@k 비교는 수행하지 않았고 필요 시 exact 검색을 기준으로 별도 평가한다. 10만 건 검색을 항상 충분히 빠르다고 보장하지 않으며 예상 캡스톤 규모에 맞춰 판단한다.

## 실행 방법

ai/scripts/search_scale_benchmark/benchmark.py는 운영 retrieve 소스의 복사본에 단계 타이머를 삽입한다. 모델 경로는 E5 모델·tokenizer·manifest가 준비된 폴더이며 numpy/onnxruntime/tokenizers가 있는 환경에서 실행한다. 운영 DB와 무관한 새 폴더를 사용한다.

```powershell
python ai/scripts/search_scale_benchmark/benchmark.py --repo . --model "<E5 모델 폴더>" --folder "<새 결과 폴더>" --size 1000 --prepare --repeat 4
python ai/scripts/search_scale_benchmark/benchmark.py --repo . --model "<E5 모델 폴더>" --folder "<같은 결과 폴더>" --size 1000 --binary --repeat 4
```

먼저 JSON fixture를 준비하고 그다음 --binary로 변환·비교한다. --prepare와 --binary를 동시에 사용하지 않는다. 1만/10만은 --size를 변경한다. --state cold/partial/selective, --scope-cap 1000, --cold-new 옵션으로 캐시·사용자 범위를 구분한다. --prepare는 같은 폴더에 반복하지 않는다. phase 이름 cache_read_json은 비교 편의를 위해 유지되며 이진일 때 복원과 체크섬 비용을 포함한다.

incremental.py는 --repo, --model, --folder, --mode eager 또는 lazy로 저장 시/검색 시 임베딩을 비교한다. local_targets.py는 --repo, --model, --out으로 프로필 규모를 별도 평가한다. incremental.py의 대규모 fixture 준비와 실제 서비스 저장 처리 시간은 구분한다.

재현용 숫자 요약은 ai/evaluation/binary-cache-comparison.json, runtime-cache-comparison.json, binary-amend1000-summary.json에 있다. 모델·대형 DB·개인정보·인증키는 포함하지 않는다.

## 회귀 검증 및 제한

사용자·대응표 격리, 복원 권한, 기억 제외·수정·삭제, 모델 변경, 캐시 손상·변환 실패·재시도 테스트를 수행했다. HTTP TestClient는 이 Windows 실행 환경의 asyncio socketpair 초기화에서 멈춰 전체 실행을 중단했다. HTTP 테스트를 제외한 관련 검사 결과를 명시하며 전체 테스트가 모두 통과했다고 주장하지 않는다.

실제 모바일·배포 LLM·여러 서버 프로세스·1천 건 동시 수정·10만 건 전체 캐시 유실 복구는 검증하지 않았다. 새 기록 추가 실험의 단계별 지연·메모리는 docs/append-stage-memory.md와 ai/evaluation/append-stage-memory.json으로 보완했다. 캡스톤 범위 제외 항목과 이슈 완료 판정은 리뷰에서 명시한다.

기존 JSON 변환·복귀 절차는 docs/binary-cache.md를 따른다.

추가 기록 100건의 단계별 지연·메모리 측정과 재현 방법은 [새 기록 추가 측정](append-stage-memory.md)을 참고한다.
