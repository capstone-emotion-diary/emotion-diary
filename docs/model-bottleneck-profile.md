# 마스킹 요청의 동작별 병목 측정

`scripts.benchmark_local_models`의 상세 프로파일은 실제
`prepare → finalize → roundtrip → restore`를 실행하고 요청 하나의 시간을 분해한다.
스마트폰 없이 Linux CPU 컨테이너에서 실행한다. 발열·배터리를 수집하지 않는다.
원문 span은 사람이 지정한 합성 입력이며 NER 모델의 시간은 포함하지 않는다.
응답 복원에는 합성 masked payload를 사용한다. 외부 서버 응답 생성·전송·앱 bridge도 범위 밖이다.

## 기록하는 동작

| 구성 요소 | 실제 측정 범위 |
|---|---|
| `provided_span_alignment`, `known_alias_review` | 입력 span 정렬·검사, 기존 별칭 누락 점검 |
| `candidate_profile_python` | 대상·별칭·관찰 프로필의 Python 구성 |
| `e5_tokenize` | 실제 HF 토큰화 |
| `e5_onnx` | 실제 ONNX Runtime 실행 |
| `e5_tensor_pool_l2` | 텐서 준비, mask pooling, L2 정규화와 벡터 반환 |
| `vector_cache_python`, `candidate_rank_python` | 벡터 캐시 키·역직렬화·정규화, 코사인 점수·별칭 우선순위·정렬 등 Python 처리 |
| `gbnf_build`, `prompt_build`, `resolver_prompt_python` | 요청별 grammar와 현재 문맥·후보 JSON 구성 및 입력 예산 검사 |
| `qwen_prefill` | llama.cpp가 보고한 입력 프롬프트 처리 시간 |
| `qwen_decode` | llama.cpp가 보고한 출력 토큰 생성 시간 |
| `qwen_http_and_server_other` | 로컬 HTTP wall에서 prefill·decode를 뺀 잔여 시간. 직렬화·서버 준비·통신·HTTP 응답 파싱 등이 포함됨 |
| `qwen_json_decode`, `decision_validation` | 모델 출력 JSON 파싱과 기존 판정 검증 |
| `sqlite_read`, `sqlite_fetch`, `sqlite_write` | SQLite 호출과 행 가져오기. write 호출 안에서 수행되는 암시적 commit도 해당 호출 시간에 포함 |
| `sqlite_begin_rollback`, `sqlite_commit` | 명시적 트랜잭션 시작·롤백·commit |
| `finalize_tokens_payload_python` | 토큰 선택·발급, span 치환, payload·snapshot 생성 및 검사 등의 Python 처리 |
| `roundtrip_python`, `response_restore_python` | 위치별 원문 복원과 허용 토큰 기반 응답 복원 |
| `prepare_python`, `pipeline_python_other` 등 | 위 구간에 속하지 않는 나머지 Python 작업과 계측 오버헤드 |

SQLite 구간은 전체 요청에서 발생한 DB 호출을 모은 것이다. 예를 들어 embedding cache 쓰기와
finalize 저장을 모두 포함한다. `finalize_tokens_payload_python`은 순수 문자열 splice 한 줄만의
시간이 아니라 DB 내부 호출 시간을 제외한 finalize의 Python 처리 시간이다.

## 중복 합산 방지

이벤트마다 다음 두 시간을 저장한다.

- `inclusive_ms`: 내부에서 호출한 작업까지 포함한 시간.
- `self_ms`: 직접 실행한 자식 구간 시간을 뺀 해당 구간만의 시간.

`components`는 **self 시간**만 합산한다. 상위 `prepare` 시간과 그 안의 LLM 시간을 다시
더하지 않는다. 따라서 요청별 구성 요소 합계는 `total_ms`, 기여율 합계는 100%가 된다.
`accounting_error_ms`로 계산 잔여도 확인한다.

엔진 prefill·decode 시간은 로컬 HTTP 호출의 **내부 구성**으로 배치한다. 엔진 합계가 HTTP
wall을 넘거나 엔진 시간이 없으면 `engine_partitioned=false`로 기록하고 HTTP 전체를 유지한다.
음수 잔여를 0으로 바꾸거나 동일 시간을 두 번 더하지 않는다.

각 구간의 p50/p95는 독립적인 통계라 p50들을 더하면 전체 p50과 일치하지 않을 수 있다.
Actions summary의 기여율 표는 **전체 중앙값에 가장 가까운 실제 요청 하나**를 선택해
분해한다. JSON에는 모든 요청의 구간과 중첩 이벤트, 반복별 토큰 수가 남는다.

## 비교 조건 고정

최종 확정은 관찰 문맥과 다음 프롬프트를 바꾼다. 반복마다 같은 SQLite seed를 타이머 밖에서
복사해 대상 ID·관찰·프롬프트·캐시 상태가 앞선 finalize 때문에 달라지지 않게 한다.

- `query_miss` 기본값: 기존 대상의 passage 벡터는 캐시하고 query 벡터만 실행 전에 지운다.
  새 입력의 E5 query 추론을 요청당 다시 실행한다. 모델·커널은 워밍업된 상태다.
- `warm`: query와 passage 벡터를 모두 재사용한다. 임베딩 캐시 적중 상황을 측정한다.

미확정 결과는 사용자 확인 없이 강제로 finalize하지 않는다. `confirmation_required`이면
blocked 상태와 실행하지 않은 복원 구간을 기록한다. 수행하지 않은 구간을 0ms 표본으로
평균 내지 않으며 `finalized_count`와 구간별 표본 수를 함께 확인한다.

## 실행

기존 [모델·컨테이너 준비](model-speed-benchmark.md)를 마친 뒤 `ai/`에서:

```sh
docker run --rm --network none --cpus 2 --memory 4g --memory-swap 4g \
  --user "$(id -u):$(id -g)" \
  --mount "type=bind,src=$PWD/models,dst=/models,readonly" \
  --mount "type=bind,src=$PWD/runtime/model-speed,dst=/out" \
  emotion-diary-model-benchmark \
  --e5-dir /models/multilingual-e5-small-portable \
  --gguf /models/Qwen3-1.7B-Q4_K_M.gguf \
  --profile-only --profile-cache query_miss \
  --iterations 3 --warmups 1 --out /out/component-profile.json
```

`--profile-only`는 별도의 직접 Qwen 비교 호출을 생략하고 실제 요청 구간에 집중한다.
생략하면 기존 직접 Qwen 비교도 함께 실행한다. 초기화·서버 준비 비용은 요청당 처리와
별도로 남긴다. 모델 로딩과 요청 처리를 중복해서 전체 요청에 더하지 않는다.

진단 도구의 HTTP 기한은 기본 300초이며 `--request-timeout`으로 30~600초를 지정할 수 있다.
기존 앱·네이티브의 기한은 바꾸지 않는다. 120초를 넘긴 호출은 `over_120s_reference`로
따로 표시한다. 느린 GitHub CPU에서 120초에 중단돼 내부 구간을 끝까지 측정하지 못하던
경우를 구분하기 위한 설정이며, 초과 요청을 앱 성능 기준 통과로 간주하지 않는다.

GitHub Actions의 수동 `model_benchmark=true`는 상세 프로파일을 실행한다.
`profile_cache`에서 `query_miss` 또는 `warm`을 선택하며 `model-speed-cloud-cpu` artifact와
Actions summary에서 요청별 기여율을 확인한다.

```sh
gh workflow run ci.yml --repo capstone-emotion-diary/emotion-diary \
  --ref feat/local-context-linking -f model_benchmark=true \
  -f benchmark_iterations=3 -f profile_cache=query_miss
```

현재 합성 작업 부하는 등록 대상 5명, 멘션 1개/3개, 후보 예산 5개다. 각 프로파일은 실제
E5·Qwen 실행과 SQLite 저장·복원을 측정하지만 Android ARM/JNI 경로의 절대 시간은 아니다.

## 2026-10-28 클라우드 실측

AMD EPYC 9V74, x86_64, CPU quota 2개·메모리 4 GiB·추론 2스레드, Qwen3-1.7B Q4와 범용 FP32 E5로 실행했다. 조건별 워밍업 1회 후 3회 측정했다. query는 매번 실제 E5로 계산하고 기존 후보 passage만 캐시했다. 프롬프트 캐시는 모든 호출에서 0토큰이다.

아래는 조건별 전체 시간이 중앙값인 **실제 요청 하나**의 분해다. 행은 중복되지 않고 전체와 합계가 일치한다.

| 동작 | 멘션 1개 | 비중 | 멘션 3개 | 비중 |
|---|---:|---:|---:|---:|
| Qwen 입력 처리(prefill) | 22.073 s | 85.160% | 43.080 s | 79.738% |
| Qwen 출력 생성(decode) | 3.803 s | 14.672% | 10.844 s | 20.072% |
| E5 토큰화·ONNX·정규화 | 14.14 ms | 0.055% | 65.69 ms | 0.122% |
| 후보 검색·벡터 캐시 Python | 1.98 ms | 0.008% | 5.50 ms | 0.010% |
| SQLite 읽기·쓰기·commit | 5.91 ms | 0.023% | 11.44 ms | 0.021% |
| 토큰 확정·치환·복원 Python | 0.33 ms | 0.001% | 0.60 ms | 0.001% |
| 프롬프트·검증·로컬 HTTP·기타 | 21.24 ms | 0.082% | 19.53 ms | 0.036% |
| **전체** | **25.920 s** | **100%** | **54.027 s** | **100%** |

입력 토큰은 각각 1,328 / 2,225개, 출력은 56 / 147개다. E5 ONNX 실행 횟수도 요청당 1회 / 3회로 확인했다. 6개 요청 모두 사용자 확인 없이 확정 가능한 모델 판정이었으며 확정·원문 왕복·응답 복원을 실제로 실행했다.

주 병목은 **Qwen 입력 프롬프트 처리**이며 다음이 출력 생성이다. 이 조건에서 두 엔진 구간을 합치면 전체의 약 99.8%다. 후보 정보·고정 지침의 입력 토큰 수를 줄이는 실험이 우선이며, 정확도 검증은 별도로 유지해야 한다. 이 결과는 위 작업 부하와 클라우드 CPU 조건에 한정한다.
