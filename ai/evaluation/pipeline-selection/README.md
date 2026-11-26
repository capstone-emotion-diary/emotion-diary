# 한국어 일기 마스킹 평가

`blinded-diary-v1.json`은 가상 일기 36건으로 구성한 선택용 평가셋이다. 각 사례는 별도 인물 목록과 빈 SQLite 저장소에서 시작한다. 이름·기관·연락처·지칭 48개에 원문 위치(유니코드 코드 포인트), 대상 유형, 예상 대상을 지정했다. 7건은 한 곳 이상에서 사용자 확인이 필요하고 29건은 의미상 자동 처리가 가능하다. 서술과 정답은 모델 호출 전에 고정했다. 자료는 평가용으로 직접 생성했으며 사람 이용자 분포나 독립된 사람 평가자의 일치도를 측정하지 않았다.

| 필드 | 의미 |
| --- | --- |
| `source` | `name`은 앞단의 이름·기관 탐지 대상, `contact`는 전화·메일, `reference`는 지칭·관계 표현 |
| `target` | 등록 목록의 키, 신규 인물·기관·연락처의 그룹 키 또는 보류를 뜻하는 `null` |
| `new_canonicals` | 새 그룹이 생성됐을 때 응답 토큰을 복원할 대표 표기 |

**정답 위치 경로**에서는 이름·기관의 정답 위치를 공급한 뒤 실제 연락처 규칙, 기존 별칭 점검, 지칭 보완, E5, Qwen, 계획 검증과 로컬 확정을 실행한다. **실제 탐지 경로**에서는 이 위치 공급 단계를 한국어 ONNX 탐지기로 교체한다. 같은 사례를 비교하는 모든 형식에 대해 Qwen이 받기 전의 후보 목록과 문맥 해시가 일치해야 한다.

사례 정확 일치는 모든 범위·유형, 필요한 보류, 기존 ID, 새 그룹의 분할을 함께 요구한다. 자동 오확정은 틀린 상태로 전송문이 만들어진 사례 수다. 전송한 경우에는 실제 발급 토큰으로 동일 인물과 서로 다른 인물의 분할을 확인한다. 원문 누락은 전송한 문장의 민감한 이름·기관·연락처 위치 중 마스킹 밖에 남은 부분을 센다. 대명사는 별도로 채점한다. 복원 검사는 원문 전체의 왕복 검사와, 발급된 토큰만으로 만든 합성 답변이 정답 대표 이름들로 복원되는지 확인하는 검사로 나뉜다. 동명이인의 잘못된 ID는 대표 이름 철자가 일치해도 오답이다.

선택 순서는 실행 오류 0건, 기존 형식 자동 확정 건수의 75% 이상을 올림한 처리량, 자동 오확정 최소, 사례 정확 일치 최대, 불필요한 보류 최소, 전송 준비시간 중앙값 최소 순이다. 36건에서 모델 4개와 형식 4개를 비교한다. `confirmation-diary-v1.json` 24건은 예비 자료로 남겨 두었다. 최종 확인에는 새로 작성한 [한국어 일기 120건](confirmation-diary-120-v1.json)을 사용한다.

### 최종 평가 자료

서로 다른 세 작성 작업에서 가상 일기를 40건씩 작성했다. 일기마다 독립된 인물 목록과 상황을 설정했고, 첫 어절부터 마지막 어절까지 읽고 정답 위치와 대상, 보류 여부를 지정했다. 문장·표기 위치·대상을 모델 평가 전에 고정하고 난수 시드 4070으로 섞었다. 독립된 사람의 재주석은 거치지 않았다. 사례는 보류·동명이인·조직·연락처·일반 단어 등에서의 실패를 비교하기 위한 것으로 실제 사용 빈도를 반영하지 않는다.

기존 60건과 새 120건 사이에 사례 ID, 원문, 민감한 표기를 유형명으로 치환한 원문, 등록·신규 대표 표기가 겹치지 않았다. 한 건 안의 반복 표현과 서로 다른 동명이인에게는 의미에 맞는 같은 표기도 사용한다. 총 169개 위치에 사람 122개, 기관 30개, 이메일 9개, 전화 8개가 있다. 표현 수가 0·1·2·3개인 일기는 각각 12·55·45·8건이다. 18건은 주어진 정보로 대상 한 곳 이상을 결정할 수 없어 반드시 보류해야 하며, 102건은 원칙적으로 확정할 수 있다. [구성 집계와 파일 해시](confirmation-120-audit.json)

본문 길이는 46~343자이며 중앙값은 73자다. 사례마다 사전 등록 대상은 0~3개다. 여러 날에 걸친 대화, 수천 자의 일기, 등록 인물이 많은 사용자의 전체 파이프라인 품질은 이 자료의 범위 밖이다. 등록 인물 100명에서 검색 단계만 측정한 별도 실험은 측정 보고서에서 확인할 수 있다.

실행은 `ai/`에서 한다. 컨테이너에 모델과 코드를 읽기 전용으로 마운트한다. 요청마다 프롬프트 재사용을 끄고, 사례별로 형식 실행 순서를 회전한다. 모델 로드와 별도 입력으로 한 차례 예열한 뒤 지연을 잰다. 사례당 각 조건 한 번인 분포이며 같은 입력을 반복한 성능 인증은 별도다.

```powershell
./benchmark/run-limited-gpu.ps1 -EngineDir ./runtime/gpu-engine-b11879/bin -NerDir ../../models/korean-pii-ner -Image capstone-mask-lab:e83b97a -Mode diary -DutyPercent 100 -ResultDir runtime/pipeline-selection/blinded-v1
python -m scripts.score_diary_records --run-dir runtime/pipeline-selection/blinded-v1 --suite evaluation/pipeline-selection/blinded-diary-v1.json --out evaluation/pipeline-selection/qwen-1.7b-q4-paired.json
```

Qwen3-1.7B Q4 측정의 `qwen-1.7b-q4-paired.json`에는 모델·자료 해시, GPU 배치 근거, 각 사례의 정답 여부와 응답 시간, 발급 토큰을 포함한다. `changes`는 실제 토큰으로 다시 계산했을 때 원 보고서와 달라진 채점 항목이 있는 사례다. 상태가 보류면 실제 발급 토큰이 없으므로 저장된 계획을 기준으로 평가한다.

### 동명이인·동일 별칭 보류 실험

`scripts.replay_typed_collisions`는 저장된 탐지 결과 중 사람·기관의 표기가 같은 유형의 서로 다른 두 등록 대상 이상에 정확히 일치하면 해당 표현을 보류한다. 이름·별칭 비교에는 기존 검색기의 정규화를 이용한다. 비교 대상은 해당 사용자가 사전에 등록한 대상과 별칭이다. 이 결정에 정답, 모델 출력, 문맥상의 직업 단서는 사용하지 않는다. 표현 하나라도 보류하면 전송을 멈추며, 정확도는 그 밖의 표현까지 포함해 다시 계산한다. 이 실험은 완료한 추론의 기록을 재평가하므로 속도 개선이나 실제 사용자 확인 경험은 측정하지 않는다.

```sh
python -m scripts.replay_typed_collisions --suite evaluation/pipeline-selection/blinded-diary-v1.json --run-dir runtime/pipeline-selection/blinded-v1 --format legacy --out evaluation/pipeline-selection/q4-legacy-collision-replay.json
```

같은 기준을 실제 합성 평가 경로에 적용하려면 GPU 실행기에 `-DiaryCollisionReview`를 추가한다. Qwen 판정 뒤 확정하기 전에 이 사용자의 SQLite에서 확인된 이름과 별칭을 검사한다. 직접 충돌한 표현과 그것을 선행사로 선택한 후속 표현은 보류한다. SQLite의 기존 확정 절차가 이 요청 전체의 전송문 발급을 막는다. 기본 경로로 실행한 결과와 비교할 수 있도록 평가 보고서에 실험 선택 여부와 직접·종속 보류 위치를 기록한다.

### RTX 4070 SUPER에서 120건 재현

4B 가중치에는 공식 배포본 `Qwen3-4B-Q4_K_M.gguf`를 사용했다. 아래의 SHA-256은 다운로드한 파일을 실행 전 다시 검증한다. 결합 탐지기는 `python -m benchmark.combined_frontend --export-source runtime/pipeline-selection/combined-source`로 고정된 Git 커밋에서 가져올 수 있다. [Qwen 고정 리비전](https://huggingface.co/Qwen/Qwen3-4B-GGUF/tree/bc640142c66e1fdd12af0bd68f40445458f3869b) · [결합 탐지 실험 환경](../../benchmark/combined-frontend.md)

실행 위치는 `ai/`다. 모델·ONNX 탐지기·CUDA 엔진·결합 탐지기 소스는 [측정 보고서](../../../docs/masking-container-comparison.md)의 버전과 동일하게 준비한다. 같은 사례 순서로 네 조건을 차례로 실행한다. 네 번째 조건은 4B의 최종 측정이 완료되기 전에 정한 모델 크기 대조군이다. 보류 기준과 탐지기를 동일하게 두고 1.7B로 바꿔 별도로 비교한다. 완전히 새 모델을 불러오는 시간과 예열은 분포에서 제외한다. 전송 가능한 사례는 확정까지, 사용자 확인이 필요한 사례는 보류를 판단할 때까지 측정한다. 같은 이름이 겹쳐 정렬 단계에서 차단되는 등의 명시적 예외는 실패 코드와 건수를 별도로 센다.

```powershell
$common = @{
    EngineDir = './runtime/gpu-engine-b11879/bin'
    NerDir = '../../models/korean-pii-ner'
    Image = 'capstone-mask-lab:e83b97a'
    Mode = 'diary'
    DutyPercent = 100
    CpuLimit = '2'
    Threads = 2
    UBatch = 256
    MemoryGiB = 4
    DiarySuite = 'confirmation-diary-120-v1'
    DiaryNerOnly = $true
}
$run = 'runtime/pipeline-selection'
$winner = @{
    DiaryFrontend = 'combined-fp32'
    DiaryFormats = 'input'
    DiaryModel = './models/Qwen3-4B-Q4_K_M.gguf'
    DiaryModelSha = '7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5'
}
./benchmark/run-limited-gpu.ps1 @common -DiaryFrontend current -DiaryFormats legacy -ResultDir "$run/confirm120-control"
./benchmark/run-limited-gpu.ps1 @common @winner -ResultDir "$run/confirm120-selected"
./benchmark/run-limited-gpu.ps1 @common @winner -DiaryCollisionReview -ResultDir "$run/confirm120-guarded"
./benchmark/run-limited-gpu.ps1 @common -DiaryFrontend combined-fp32 -DiaryFormats input -DiaryCollisionReview -ResultDir "$run/confirm120-small-guarded"
python -m scripts.compare_confirmation_runs --runs $run --suite evaluation/pipeline-selection/confirmation-diary-120-v1.json --out evaluation/pipeline-selection/confirmation-120-comparison.json
```

전체 지표와 짝별 차이는 [네 조건 집계](confirmation-120-comparison.json)에 있다. 480건을 독립 재채점해 실제 발급 토큰과 원문 위치, 원문 노출과 복원을 대조했으며 원 집계와 달라진 사례는 0건이었다. 각 일기의 ID로 다음 기록과 정답을 대조할 수 있다. [기존 1.7B](confirm120-control-paired.json) · [4B 입력 압축](confirm120-selected-paired.json) · [4B 등록 이름 충돌 보류](confirm120-guarded-paired.json) · [1.7B 같은 보류](confirm120-small-guarded-paired.json)
