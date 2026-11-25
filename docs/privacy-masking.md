# 로컬 개인정보 마스킹과 메모리 API

로컬에서 개인정보를 토큰으로 바꾸고 FastAPI에서 치환 기록을 저장·검색·응답한 뒤 로컬에서 복원합니다. 초기 범주는 사람, 기관, 전화, 이메일입니다. 이름·기관 탐지는 Qwen 또는 선택적 NER, 연락처는 지원 형식 정규식을 사용합니다. 비교용으로 사람 이름만 찾는 선택적 OpenAI Privacy Filter 경로가 있습니다.

대상 연결을 포함한 현재 구조는 [마스킹 파이프라인 구현 요약](masking-pipeline-overview.md)을
참고합니다. 탐지와 동일 대상 판정, prepare/finalize, 전송과 두 종류의 복원을 구분합니다.

```text
로컬 CLI: 원문 → 탐지 → 대상 확인 → 치환
                      ↓ 인증된 JSON HTTP
FastAPI: 치환 기록 → E5/HTTP 임베딩 → 과거 검색 → 모델 응답
                      ↓ 치환 응답
로컬 CLI: 토큰 검사 → 로컬 대응표로 복원
```

PC 실행 코드는 Python CLI입니다. Android에는 검증 대상 span을 받는 화면 없는 백그라운드 모듈도 있으며, [호출 경계](background-pipeline.md)를 참고합니다. Expo 화면이나 Java의 일기 API에 연결한 상태는 아닙니다. 기존 Java→FastAPI 상태 확인 경로와 함께 같은 FastAPI 앱에서 `/v1/memory`를 제공합니다. 현재 이 메모리 API의 기본 벡터 저장은 SQLite 전수 코사인 검색입니다.

## 실행 환경

`ai/`에서 Python 3.11 이상 가상 환경을 사용합니다. 실제 모델을 연결한 PC 동작 확인 환경은 Windows x64/Python 3.12입니다. Android 기기 추론과 휴대폰-PC 통신은 아직 확인하지 않았습니다.

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-privacy.txt
```

코어 CLI만 설치할 때는 `python -m pip install -e .`를 사용할 수 있습니다. API·모델 의존성은 `pyproject.toml`의 `api`, `models` 선택 항목으로도 제공합니다. 설치만으로 모델 가중치를 받지는 않습니다.

## 모델 준비와 실제 시연

아래 명령은 `ai/` 기준입니다. Windows x64 엔진과 고정 revision·해시의 모델 파일을 준비합니다.

```bash
python -m scripts.setup_local_model --size 1.7B
python -m scripts.setup_embedding
python -m scripts.setup_ner
```

다른 플랫폼에서 `setup_local_model`은 `--model-only --size 1.7B`로 가중치만 받고 llama.cpp `b11879` 엔진을 따로 빌드해 `vendor/llama.cpp/b11879/llama-server`에 둡니다. 이 경로의 기기별 동작·성능은 별도 확인이 필요합니다.

NER 탐지 + E5 의미 검색 + Qwen 응답:

```bash
python -m scripts.run_demo --semantic --ner-dir models/korean-pii-ner --ner-int8
```

Qwen 탐지 + E5 의미 검색 + Qwen 응답:

```bash
python -m scripts.run_demo --semantic --strategy verified
```

실행기는 모델을 시작하고 실제 FastAPI HTTP 요청을 보낸 뒤 직접 시작한 모델을 종료합니다. 다른 프로세스가 포트를 쓰면 실패하며 기존 출력 폴더를 덮어쓰지 않습니다. 기본 모델 포트는 8086입니다. 출력 위치를 생략하면 `ai/runtime/`에 새 폴더를 만듭니다.

이미 받은 모델·vendor를 다른 곳에 보관했다면 `--assets-dir 경로`로 공통 상위 폴더를 지정할 수 있습니다. NER 경로도 실제 위치를 지정합니다. 모델이 없는 상태에서 가짜 탐지나 고정 응답으로 대체하지 않습니다.

시연 문장은 친구·동료 김민수, 가람대학교, 전화·이메일입니다. 대상 선택은 스크립트가 작성하는 확인 JSON이고 자동 동명이인 판별은 아닙니다. 정답 비교·후보 자동 수정·정확도 집계는 하지 않습니다. 처리 완료여도 오탐·미탐·부자연스러운 응답이 남을 수 있으므로 실제 파일을 읽습니다.

결과 폴더:

| 경로 | 내용 |
|---|---|
| `phone/` | 원문, 탐지 후보·추적, 확인 결정, 대응표 DB, 복원 결과 |
| `wire/` | 실제 전송·응답 JSON |
| `server/` | 치환 기록·벡터·응답 DB |
| `report.json`, `runner.json` | 실제 사용 모델과 실행·종료 상태 |

## 임의 문장의 로컬 탐지와 확정

입력 파일은 UTF-8 JSON의 두 필드만 사용합니다. 아래는 설명용 입력입니다. 파일을 `runtime/input.json`으로 저장합니다.

```json
{
  "request_id": "custom_001",
  "text": "김민수와 가람대학교에서 만났다."
}
```

```bash
python -m privmask prepare --input runtime/input.json --ner-dir models/korean-pii-ner --ner-int8 --out runtime/prepared.local-only.json
```

기본 로컬 DB는 `runtime/phone/local.sqlite3`, scope는 `demo`입니다. CLI 전역 옵션 `--db`, `--scope`는 `prepare` 등 하위 명령 앞에 둡니다. LLM 탐지는 NER 옵션 대신 실행 중인 모델의 `--model-url http://127.0.0.1:8081/v1 --model Qwen3-1.7B-Q8_0 --strategy verified`를 사용합니다.

`pending`이 비었으면 확정할 수 있습니다.

```bash
python -m privmask finalize --request-id custom_001 --out runtime/request.json
python -m privmask roundtrip --request-id custom_001 --out runtime/roundtrip.local-only.json
```

`pending`이 있으면 출력에 있는 실제 지문·mention·엔터티 ID로 확인 JSON을 작성합니다. 아래 자리표시자는 실행 전에 실제 값으로 바꿉니다.

```json
{
  "request_id": "custom_001",
  "local_fingerprint": "COPY_FROM_PREPARED",
  "decisions": [
    {
      "mention_id": "m1",
      "action": "select_existing",
      "entity_id": "COPY_FROM_CANDIDATES"
    }
  ]
}
```

```bash
python -m privmask finalize --request-id custom_001 --confirmation runtime/confirmation.local-only.json --out runtime/request.json
```

새 동명이인은 `action=create_new`와 선택적 `canonical`, `label`을 사용합니다. 여러 위치를 같은 새 대상으로 만들려면 같은 `new_group`과 일치하는 유형·canonical을 명시합니다. 기관에도 같은 연결 정책이 적용됩니다.

기본 strict는 기존 이름 후보가 하나뿐이어도 확인을 요구합니다. 새 이름이 한 번만 나오면 임시 대상으로 생성할 수 있습니다. 등록된 별칭을 모델이 놓치면 별칭 검토 후보를 추가하고 다시 확인합니다. `not_entity`는 그 보완 후보에만 허용합니다.

### 선택: OpenAI Privacy Filter

[openai/privacy-filter](https://huggingface.co/openai/privacy-filter)(Apache-2.0)를 모델 카드의 transformers `AutoModelForTokenClassification` 방식으로 실행합니다. 기본 탐지기(Qwen, `verified`, `strict`)는 그대로이며 `--pf-dir`를 줄 때만 사용합니다. `--ner-dir`와 함께 줄 수 없습니다.

```bash
python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.14.1
python -m pip install -r requirements-privacy.txt -r requirements-privacy-filter.txt
python -m scripts.setup_privacy_filter      # 약 2.83GB, ai/models/privacy-filter
python -m privmask prepare --input runtime/input.json --pf-dir models/privacy-filter --out runtime/prepared.local-only.json
```

- **기관(ORGANIZATION)은 탐지하지 않습니다.** 모델에 기관 라벨이 없습니다. `--pf-dir` 단독 사용 시 학교·회사 이름은 치환 문장에 남습니다.
- 라벨 매핑은 `private_person` → PERSON만 사용합니다. `private_phone`·`private_email`은 정규식이 담당하므로 기본은 버리고, `--pf-contacts`를 주면 정규식이 놓친 것만 보완합니다. 보완 값이 지원 형식(정규식 전체 일치)이 아니면 원문이 넘어가지 않도록 `privacy_filter_unsupported_contact`로 멈춥니다.
- `private_address`, `private_url`, `private_date`, `account_number`, `secret`은 마스킹 대상이 아니므로 버리고 `measurement.privacy_filter.discarded_labels`에 개수만 남깁니다.
- 해석은 argmax + 엄격 BIOES입니다. 구간은 B/S에서만 시작하고 이어지지 않는 I/E는 버려 `invalid_bioes_tags`에 셉니다. 공식 `opf` 패키지의 Viterbi 해석·동작점은 사용하지 않습니다.
- `--pf-threshold`(0~1, 기본 0)는 구간 토큰 확률(softmax 최댓값)의 최솟값이 기준보다 낮은 구간을 버립니다. 버린 개수는 `below_threshold`입니다.
- 구간은 원문 오프셋 그대로이며 기존 `align` 검증을 통과해야 합니다. 앞뒤 공백만 제외하고 조사는 자르지 않습니다(예: `한서진이랑`).
- 입력이 토크나이저 최대 길이(128,000 토큰)를 넘으면 1/4씩 겹치는 창으로 나눠 실행하고 같은 범주의 겹치는 구간을 합칩니다.
- 시작할 때 `manifest.json`의 SHA-256(4개 파일)을 대조하고 `HF_HUB_OFFLINE=1`, `local_files_only=True`로 로컬 파일만 읽습니다. `trust_remote_code`는 쓰지 않습니다(transformers 내장 모델). 로딩·추론 실패는 오류로 멈추며 탐지 없이 다음 단계로 넘어가지 않습니다.
- transformers는 5.15.1로 고정합니다. 5.16 이상은 `tokenizers>=0.23.1`을 요구해 NER의 `tokenizers==0.22.2`와 충돌합니다.
- 실행마다 2.8GB 해시 검증과 로딩으로 CPU에서 약 30초가 걸립니다.

NER과 나란히 비교(합성 문장 20개, 정답 비교 없음):

```bash
python -m scripts.compare_detectors --ner-int8
```

실제 모델 테스트는 `pytest -m privacy_filter_model`이며 모델 파일이 없으면 건너뜁니다. 모델 없는 단위 테스트는 `pytest -m "not privacy_filter_model"`입니다.

수동 후보 수정은 `review --source-request-id 원래ID --request-id 새ID --candidates 후보파일 --out 출력파일`을 사용합니다. 후보 파일은 `candidates` 배열 안에 `sentence_id`, `surface`, `type`, 선택적 `occurrence`를 둡니다. 원래 모델 결과를 보존하고 `manual_review`로 구분합니다. 이미 확정된 요청을 덮어쓰지 않습니다.

### 평가용 옵션

CLI와 평가 스크립트는 `privmask.detectors.build_detector(method, ...)`로 같은 방식의 탐지기를 만듭니다. `method`는 `llm`, `ner`, `privacy_filter`, `combined`입니다.

```python
from privmask.detectors import build_detector

detector = build_detector("ner", directory="models/korean-pii-ner", quantized=True, keep_all_labels=True)
mentions = detector.detect(text)          # 운영과 같은 결과(4종류)
extra = detector.discarded_mentions      # 운영에서 버리는 라벨 구간
```

- `keep_all_labels`(기본 `False`)는 평가 전용입니다. 켜면 운영에서 버리는 라벨 구간(NER의 PLACE·ADDRESS·DATE 등, Privacy Filter의 `private_address`·`private_date` 등)을 원문 오프셋과 함께 `discarded_mentions`에 담습니다. 이 구간의 `type`은 `OTHER`입니다. `detect()` 반환값과 `measurement`는 옵션과 관계없이 같고, 버린 구간은 대응표·전송 경로에 들어가지 않습니다. CLI는 이 옵션을 켜지 않습니다. LLM 경로는 모델 라벨이 없어 `keep_all_labels_unsupported`로 거부합니다. `discarded_mentions`의 `surface`에는 원문이 들어 있으므로 로그·결과 파일에는 오프셋과 라벨만 남깁니다.
- 각 `Mention`에는 모델의 원래 라벨 `raw_label`이 있습니다(NER `NAME`·`ORGANIZATION`, Privacy Filter `private_person`·`private_phone`·`private_email`). 정규식·LLM·수동 검토·별칭 보완 결과는 `None`입니다. `to_dict()`에는 넣지 않으므로 prepare 출력과 `local_fingerprint`, 확인 JSON 형식은 그대로입니다. `Mention.from_dict()`는 `raw_label`이 없는 기존 prepare 결과도 읽습니다.
- Privacy Filter의 확률 기준(`threshold`) 미만으로 버린 구간은 라벨 때문이 아니므로 `discarded_mentions`에 넣지 않습니다. `--pf-contacts`가 꺼져 있을 때의 `private_phone`·`private_email`은 들어갑니다.
- NER에는 연락처를 공백으로 가린 문장을 넣으므로 NER의 PHONE·EMAIL 라벨은 사실상 나오지 않습니다.

### 결합 탐지기 (CombinedDetector)

CLI는 `--combined`로 켭니다. 기본 전략은 `ai/privmask/combined.toml`(현재 `category_routing_ext_regex`, NER만 필요)을 따르고 `--strategy`로 바꿉니다. 전략에 필요한 모델 폴더를 `--ner-dir`·`--pf-dir`로 주며 둘을 함께 줄 수 있습니다. `--pf-contacts`·`--pf-threshold`는 결합에서 쓰지 않고(설정 파일 사용) 결합 전략 이름은 `--combined` 없이 쓸 수 없습니다. `--combined` 없이 실행하는 기존 경로(Qwen·`--ner-dir`·`--pf-dir` 단독)는 그대로입니다. 코드에서는 `build_detector("combined", ner_directory=..., pf_directory=..., combination=...)`를 씁니다.

```bash
python -m privmask prepare --input runtime/input.json --combined --ner-dir models/korean-pii-ner --out runtime/prepared.local-only.json
python -m privmask prepare --input runtime/input.json --combined --strategy union_ext_regex --ner-dir models/korean-pii-ner --pf-dir models/privacy-filter --out runtime/prepared.local-only.json
```

- 전략: `union`(PERSON = NER ∪ PF, ORG = NER, 연락처 = 정규식 + PF 보충), `intersection`(PERSON은 두 모델이 모두 잡은 것만, 비교 기준선), `category_routing`(종류별로 내부 평가에서 나은 출처, 현재 PERSON·ORG = NER, 연락처 = 정규식이라 PF를 불러오지 않음), `union_ext_regex`(union + 지역번호·점·` - ` 구분 전화 정규식), `category_routing_ext_regex`(category_routing + 확장 전화 정규식, PF 없음, 기본값).
- 확장 정규식 전략의 계좌·주민번호 정규식은 마스킹 정책(4종류) 밖이라 가리지 않고 평가용 참고 구간으로만 남깁니다. 결합 탐지, 수동 후보 검토, 전송 직전(캐시 재사용 포함), 서버 생성·스트리밍 검사 및 로컬 복원 검사는 확장 전화 형식을 공유합니다. 확장 형식 PHONE이 확정될 수 있게 `normalize`가 이 형식을 받아 숫자만 남깁니다.
- 후처리(각각 켜고 끔): `strip_josa`(이름·기관 끝 조사 한 번 떼기, 이름 끝 글자와 겹치기 쉬운 `은·이·아·야`는 남는 글자 수·뒤 글자 조건을 둠), `strip_honorific`(이름 끝 직함·호칭 떼기, 호칭만 남으면 버림, 예: `김대리 → 김`). 조사·호칭 목록은 일반 문법 기준입니다.
- 겹치는 범위는 탐지기 안에서 병합해 `overlapping_mentions`로 일기 전체가 멈추지 않습니다. 같은 종류는 범위를 합치되 다른 후보가 조사 앞에서 끝났으면 조사를 빼고, 다른 종류는 `priority.order`를 따릅니다. 정규식 연락처는 범위를 바꾸지 않고 겹치는 이름·기관 후보를 버립니다. 두 모델의 원시 구간을 직접 쓰므로 PF 단독의 `unreviewed_repeated_surface`도 나지 않습니다. PF가 지원하지 않는 형식의 연락처를 보충하려 하면 단독 PF와 같이 멈춥니다.
- NER `window` 옵션: 512토큰을 넘는 문장을 1/4씩 겹치는 창으로 나눠 실행합니다(PF 방식). 단독 NER은 기본값이 꺼짐이라 기존처럼 `ner_input_too_long`으로 멈추고, 결합 탐지기는 켭니다.
- PF threshold 기본값은 0.5입니다(PF를 쓰는 전략에서만 사용).
- 단독 NER·PF는 기존 탐지 전략을 선택할 수 있습니다. 전송·복원 검사는 탐지 전략과 관계없이 확장 연락처까지 확인합니다.

한국어 일기 120건 비교에서 선택한 PC 구성은 `--combined --ner-dir models/korean-pii-ner --link-context --link-e5-dir models/multilingual-e5-small`입니다. 파일 입력의 `privmask prepare`와 대화형 `scripts.chat talk`에서 사용할 수 있습니다. 이름·기관은 FP32 NER로 찾고 원래 범위를 보존합니다. E5 후보는 기본 5개이며 로컬 Qwen3-4B Q4_K_M 서버(기본 별칭 `Qwen3-4B-Q4_K_M`)에 중복을 줄인 `input` 형식으로 보냅니다. 같은 유형에 사용자 확인 이름·별칭이 겹치면 동명이인과 그 대상을 가리키는 후속 표현의 확정을 보류합니다.

## FastAPI에 실제 모델 설정

응답 모델 서버를 먼저 별도 터미널에서 실행합니다. Windows PowerShell 예시:

```powershell
& '.\vendor\llama.cpp\b11879\llama-server.exe' -m '.\models\Qwen3-1.7B-Q8_0.gguf' --host 127.0.0.1 --port 8081 -c 4096 -t 4 --parallel 1 --jinja --alias Qwen3-1.7B-Q8_0
```

다른 터미널에서 실제 비밀 토큰을 설정합니다. 아래 토큰은 합성 로컬 시연 예시입니다. 서버는 시작 시 환경 설정을 읽으므로 변경 후 재시작합니다.

```powershell
$env:PRIVMASK_SERVER_TOKEN = 'synthetic-demo-token-change-me'
$env:PRIVMASK_E5_DIR = 'models/multilingual-e5-small'
$env:PRIVMASK_RESPONSE_URL = 'http://127.0.0.1:8081/v1'
$env:PRIVMASK_RESPONSE_MODEL = 'Qwen3-1.7B-Q8_0'
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Linux/macOS에서는 같은 환경변수를 `export`로 설정합니다. `PRIVMASK_MEMORY_DB`는 기본 `data/privacy/memory.sqlite3`입니다. 환경변수 `.env`를 Python이 자동 로드하지는 않습니다. Compose는 저장소 루트 `.env`를 사용하고 로컬 Python은 실행 터미널에 설정합니다.

E5 대신 HTTP 임베딩을 쓰려면 `PRIVMASK_E5_DIR`를 비우고 `PRIVMASK_EMBED_URL`, `PRIVMASK_EMBED_MODEL`을 설정합니다. 둘 중 하나만 사용합니다. 선택적 모델 API 키는 `PRIVMASK_EMBED_KEY`, `PRIVMASK_RESPONSE_KEY`로 전달합니다.

송신 터미널에도 같은 Bearer 토큰을 설정한 뒤:

```bash
python -m privmask send --request-id custom_001 --server http://127.0.0.1:8000 --out runtime/response.json
python -m privmask restore --request-id custom_001 --response runtime/response.json --out runtime/restored.local-only.json
```

현재 API는 서버 설정의 한 토큰을 한 scope에 연결합니다. 요청이 주장하는 사용자 ID를 신뢰하지 않습니다. 앱 로그인·JWT·Java 사용자 인증 연동은 후속 작업입니다.

## 통신 계약과 검색 정책

`POST /v1/memory`는 Bearer 인증 후 아래 여섯 필드만 허용합니다. 원문·실제 이름 대응표·로컬 설명 라벨은 보내지 않습니다.

```json
{
  "schema_version": "2.0",
  "policy_version": "pii-v4",
  "request_id": "custom_001",
  "masked_text": "[PERSON_001]와 [ORG_001]에서 만났다.",
  "entity_refs": [
    {"type": "ORGANIZATION", "token": "[ORG_001]"},
    {"type": "PERSON", "token": "[PERSON_001]"}
  ],
  "active_types": ["PERSON", "ORGANIZATION", "PHONE", "EMAIL"]
}
```

`entity_refs`는 실제 토큰을 정렬해 계산한 목록과 같아야 합니다. 응답 필드는 `request_id`, `response_source`, `masked_response`, `retrieved_record_ids`, `retrieved_entity_refs`입니다. 알 수 없는 필드·버전·토큰, 지원 형식의 미치환 연락처를 검사합니다.

문장은 최대 20,000 코드 포인트, HTTP 본문은 최대 200,000바이트입니다. 탐지 위치는 Python 유니코드 코드 포인트의 `[start,end)`입니다. 같은 ID·다른 내용은 충돌하고 같은 요청의 재전송은 저장 응답을 재사용합니다.

검색은 같은 사용자에서 현재 토큰 중 하나 이상을 공유하는 기록을 남긴 뒤 코사인 상위 3개를 선택합니다. 같은 기관만 공유하는 기록도 포함할 수 있습니다. 토큰이 있는데 맞는 기록이 없으면 빈 결과, 입력에 토큰이 없으면 같은 사용자 내 의미 검색입니다. 현재 기록은 검색 후 저장합니다. 유사도 최소 임계값과 ANN 인덱스는 없습니다.

E5는 문서 `passage: `와 질의 `query: `를 구분해 384차원 벡터를 만듭니다. 임베딩 모델·차원이 바뀌면 기존 DB에 섞지 않고 새 DB를 사용해야 합니다. 원문 왕복은 입력 표기, 생성 응답 복원은 표준 표기를 사용합니다. 조사 자동 교정은 없습니다.

## Docker

기본 이미지는 FastAPI만 설치하고 기존 `/health`를 제공합니다. 메모리 설정이 없어도 기존 Compose와 Java 상태 확인은 동작하며 메모리 요청은 503입니다.

컨테이너에서 E5를 직접 실행할 때는 루트 `.env`에 `PRIVMASK_INSTALL_MODELS=true`, `PRIVMASK_E5_DIR=/app/models/multilingual-e5-small`과 토큰·응답 모델 주소를 설정하고 다시 빌드합니다. `ai/models/`가 읽기 전용으로 마운트되고 치환 기록 DB는 `privacy_memory_data` 볼륨에 유지됩니다.

응답·임베딩 주소는 컨테이너에서 실제로 접근 가능한 주소여야 합니다. 컨테이너의 `127.0.0.1`은 호스트 PC가 아닙니다. 호스트 이름만 바꾸면 루프백에 묶인 PC 모델 서버에 접근할 수 있다고 가정하지 않습니다. 모델 서버의 배치·네트워크 연결은 환경에 맞춰 구성합니다. 이 Docker 이미지는 원문 탐지를 위한 모델 서버가 아닙니다.

## 한계

현재 로컬 DB는 암호화하지 않고 지속 토큰으로 기록 연결이 가능합니다. 완전 익명화가 아닙니다. 탐지하지 못한 이름은 치환 문장에 남을 수 있습니다. 새 이름·짧은 별명·영문 이름, 장문, 네 범주 밖 개인정보에는 한계가 있습니다. 토큰 검사만으로 생성 응답의 사실 정확성이나 모든 새 인명 생성을 판별하지는 않습니다.

연락처 정규식은 한글 바로 뒤에 붙은 휴대폰 번호(예: `번호는010-0000-1234`)도 탐지합니다. 점 구분(`010.0000.1234`)은 아직 지원하지 않습니다.

실제 휴대폰 기종·RAM·추론 시간·발열 측정은 후속 작업입니다. NER는 생성형 LLM과 다른 분류 모델이며, 별도 decision 모델이나 NER·LLM 결합은 구현하지 않았습니다.

Privacy Filter는 모델 카드 기준 주로 영어 모델입니다. 합성 한국어 20문장 비교에서 NER보다 사람 이름을 적게 찾았고 `팀장님`, `님 표나래 선생님`처럼 호칭을 포함하거나 호칭만 잡는 경우가 있었습니다. 한국어 정확도 평가가 아니라 관찰 결과입니다.

### 구현되지 않은 것

- Qwen을 포함한 결합, 투표 방식.
- Privacy Filter의 Viterbi 해석·동작점(`opf` 패키지), ONNX 실행, GPU 실행.
- 정답 데이터 기반 정확도 평가·집계(비교 스크립트는 결과만 나란히 보여 줍니다).
- 동명이인 세밀 판단, 조사 자동 교정, 대응표 암호화.
- 휴대폰 기기에서의 실행과 앱 연동.


## 선택: 문맥 기반 대상 연결

`prepare --link-context`로 E5 후보 검색과 로컬 LLM 판정을 사용할 수 있습니다.
기존 대상 재사용, 신규 그룹 생성, 미확정, 별칭과 문맥 한정 지칭을 구분합니다.
실행·검증 범위와 Android 이식 조건은 [문맥 대상 연결](context-linking.md)을 참고합니다.
