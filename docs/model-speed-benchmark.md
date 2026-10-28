# E5·Qwen 클라우드 CPU 속도 측정

스마트폰이나 ADB 연결 없이 클라우드에서 **실제 모델**을 실행하는 근사 측정이다.
Android CPU를 에뮬레이션하거나 특정 휴대전화의 시간을 예측하는 기능은 아니다.
발열·배터리는 측정하지 않는다. x86_64와 ARM64의 ISA·메모리 대역폭·코어 성능 차이 때문에
결과에 임의의 배수를 곱해 스마트폰 성능으로 표시하지 않는다.

## 고정 조건

| 항목 | 설정 |
|---|---|
| 컨테이너 | Linux CPU, CPU quota 2개, 메모리 4 GiB, swap 추가 사용 없음 |
| E5 | multilingual-e5-small 범용 FP32 ONNX, query/passage, mean pooling + L2 |
| Qwen | Qwen3-1.7B, 공식 Q8→Q4_K_M 재양자화 |
| 로컬 기준 Q4 SHA-256 | `54c0f1203a724e9f33e76916beab3bdfaffef56cf7b42a93b1bc21319fc0bf97` |
| 엔진 | llama.cpp b11879, commit `c49edf0963a76d5e78b2a7278c9bd5b71d26c84f` |
| 추론 | 2개 스레드, context 4096, batch/ubatch 256, 출력 최대 768토큰 |
| 판정 | temperature 0, thinking 끔, 요청별 실제 GBNF, 프롬프트 캐시 끔 |
| 입력 | 사람 지정 span, 등록 대상 5명, 멘션 1개 또는 3개, 후보 예산 5개 |
| 반복 | 기본 워밍업 1회 후 5회, 수동 실행 시 3/5/10회 선택 가능 |

Qwen 출력은 기존 `ContextResolver` 검증을 거친다. 형식·근거 검증 실패나 제한 초과는
측정 성공으로 덮지 않으며 작업을 실패시킨다. 이 작은 합성 작업 부하는 일반 한국어
정확도 평가나 대규모 대상 DB의 검색 성능 평가가 아니다.

Q4 재양자화 출력은 CPU 명령어·컴파일러의 부동소수점 처리에 따라 기준 파일과 바이트가
달라질 수 있다. 공식 Q8 원본과 엔진 소스의 해시 검증은 유지하고, 생성한 GGUF의 실제
SHA-256과 `matches_reference_q4`를 기록한다. 기준과 다르면 동일 바이트의 모델로 표시하지
않는다. 준비 후 파일이 바뀌면 sidecar 해시 검증에서 거부하거나 다시 양자화한다.
서로 다른 출력의 정확도 동등성을 이 속도 측정으로 보장하지 않는다.

## 측정 구간

동작별 비중과 중첩 시간의 중복 합산을 방지하는 상세 계측은
[마스킹 요청 병목 측정](model-bottleneck-profile.md)을 참고한다. Actions는 기본적으로
상세 프로파일을 실행한다. query 벡터를 매번 다시 계산하는 `query_miss`가 기본이며,
query까지 캐시하는 `warm`도 선택할 수 있다.

- `e5_initialization`: 파일 해시 확인·토크나이저·ONNX 세션 준비.
- `e5_first_query`: 프로세스의 첫 query 임베딩 실행.
- `e5_tokenize_warm`: 워밍업 후 query 접두사 포함 토큰화.
- `e5_query_warm` / `e5_passage_warm`: 토큰화와 실제 ONNX 실행을 포함한 임베딩.
- `qwen_server_startup`: 새 프로세스의 모델·context·HTTP 서버 준비.
- `qwen_first_call`: 현재 프로세스에서 첫 실제 대상 연결 판정.
- `qwen_{1,3}_mentions_5_candidates_warm`: 실제 프롬프트·후보·grammar를 사용한 반복 판정.
- `prepare_{1,3}_mentions_5_candidates_{query_miss,warm}`: 기존 PC `MaskingEngine.prepare`
  경로의 E5 후보 검색 + Qwen 판정 + 로컬 계획 저장. passage는 캐시하고 query는 선택한
  cache 모드를 따른다. 예전 보고서의 `warm`은 query와 passage 모두 캐시한 조건이다.

`prepare` 구간은 NER·finalize 치환·서버 왕복·React Native/JNI bridge를 포함하지 않는다.
직접 Qwen 판정은 검색된 후보 프로필을 전달하며, prepare 경로는 운영 resolver의 입력
선별을 사용한다. 두 구간의 프롬프트 길이가 다를 수 있으므로 기록한 토큰 수도 함께 본다.
E5 측정은 최소 10회, Qwen/prepare는 선택한 횟수만 반복한다.

모든 구간에 실제 표본 시간과 p50/p95를 저장한다. Qwen에는 입력·출력 토큰 수,
프롬프트 캐시 재사용 토큰 수와 엔진이 반환한 prefill/decode 시간·토큰/초도 기록한다.
스트리밍을 사용하지 않으므로 첫 토큰 도착 시간(TTFT)을 직접 측정한 결과는 아니다.
적은 표본에서 p95는 큰 값에 민감하며 초기 개발 비교용이다.

초기화는 새 프로세스 기준이다. OS의 파일 캐시를 비우지 않으므로 완전한 디스크 cold start와
구분한다. 준비용 다운로드·컴파일·Q4 변환 시간은 추론 속도에 포함하지 않는다.

## GitHub Actions

기존 `.github/workflows/ci.yml`에 수동 입력을 추가했다.

```sh
gh workflow run ci.yml --repo capstone-emotion-diary/emotion-diary \
  --ref feat/local-context-linking \
  -f model_benchmark=true -f benchmark_iterations=5 -f profile_cache=query_miss
```

수동 입력을 켜면 모델 속도 작업만 실행한다. 기본 PR 검사에서는 모델을 내려받아 벤치마크를
돌리지 않고 기존 Python·앱·Android·백엔드·컨테이너 검사를 유지한다. 수동 측정과 일반
CI의 concurrency 그룹을 구분해 서로 취소하지 않는다.

Actions는 Ubuntu 24.04에서 해시를 고정한 소스로 엔진을 빌드하고 공식 Q8·범용 E5를 확인한
후 Q4를 만든다. 모델과 엔진 빌드는 cache로 재사용하며 재사용 모델의 실제 해시를 확인한다.
컨테이너 실행 중에는 외부 네트워크를 차단하며 내부 loopback HTTP로만 Qwen을 호출한다.
기기·AWS 키·추가 GitHub secret·self-hosted runner는 필요하지 않다.

실행 결과는 `model-speed-cloud-cpu` artifact의 `model-speed.json`과 서버 로그로 14일 보관한다.
모델 가중치·대응표·사용자 원문을 artifact에 올리지 않는다. 모델 미준비 등으로 보고서를
만들기 전에 실패한 경우에는 Actions 로그에서 원인을 확인한다.
GitHub 웹 UI에 새 수동 입력이 보이려면 워크플로 변경이 기본 브랜치에 반영돼야 한다.
PR 초안 유지와 병합은 별개다. 저장소 관리자 설정 변경 권한이 없어도 워크플로 코드가
실행 가능한 연결이라면 사용할 수 있다.

## 로컬 클라우드에서 재현

Python 3.12, CMake, C++ 빌드 도구와 Docker가 있는 Linux의 `ai/`에서:

```sh
python -m scripts.setup_embedding --variant portable
python -m scripts.setup_model_benchmark
docker build -f benchmark/Dockerfile -t emotion-diary-model-benchmark .
mkdir -p runtime/model-speed
docker run --rm --network none --cpus 2 --memory 4g --memory-swap 4g \
  --user "$(id -u):$(id -g)" \
  --mount "type=bind,src=$PWD/models,dst=/models,readonly" \
  --mount "type=bind,src=$PWD/runtime/model-speed,dst=/out" \
  emotion-diary-model-benchmark \
  --e5-dir /models/multilingual-e5-small-portable \
  --gguf /models/Qwen3-1.7B-Q4_K_M.gguf \
  --iterations 5 --warmups 1 --out /out/model-speed.json
```

관리형 프록시의 별도 CA가 필요한 환경에서는 Docker build에 공개 CA bundle을
`--secret id=build_ca,src=/path/to/combined-ca-bundle.pem`으로 전달한다. 일반 GitHub runner는
이 옵션이 필요 없다. 세션 인증 정보나 CA 파일을 이미지에 넣지 않는다.

이미 직접 빌드한 동일 엔진을 쓸 때는 `setup_model_benchmark --existing-bin PATH`를 사용할
수 있다. 이 경로는 바이너리 해시와 `caller_built_runtime` 출처를 기록하며, 도구가 소스
빌드까지 독립적으로 검증한 경로와 구분한다.
