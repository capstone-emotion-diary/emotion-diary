# 결합 탐지기와 동일인 판정기 연결 실험

`benchmark.combined_frontend`는 현재 Python 마스킹 엔진 안에서 별도 브랜치의 탐지기를 비교한다. 원본 커밋은 `c3705193d1a5495d35165ef85157b0cc3f71e732`이다. 공개 Git 파일 8개를 별도 네임스페이스에서 가져오고 실행 전에 지문을 검증한다. 사람·기관 탐지에는 FP32 NER, INT8 NER 또는 두 모델의 결과 합집합을 쓰고, 세 구성 모두 브랜치의 확장 연락처 규칙을 사용한다. 조사·호칭 제거 옵션은 꺼져 있다.

## 실행

저장소의 `ai/`에서 합성 자료로 CPU 확인을 실행한다.

```sh
python -m benchmark.combined_frontend --export-source runtime/pipeline-selection/combined-source
python -m benchmark.check_combined_frontend --ner-dir /path/to/korean-pii-ner --precision fp32 --out runtime/pipeline-selection/end-to-end/combined-cpu-fp32.json
```

`--precision`은 `fp32`, `int8`, `union` 중 하나다. 이 확인은 실제 NER와 파일 SQLite를 사용하고, 처음 등장한 단일 표현을 기존 로컬 엔진으로 확정한다. 사례는 점 구분 유선번호, 점 구분 모바일 번호, 기관 한 곳, 사람 두 명이다. Qwen 성능과 동일인 정확도는 실제 모델을 연결한 별도 실행에서 측정한다.

실제 판정기를 평가할 때에는 단독 벤치마크 프로세스 안에서 다음과 같이 전체 요청을 감싼다. 컨테이너에서는 위에서 내보낸 디렉터리를 읽기 전용으로 마운트하고 `CAPSTONE_COMBINED_SOURCE`에 그 경로를 넣는다.

```python
with combined_frontend(ner_dir, precision="fp32") as detector:
    prepared = engine.prepare(
        request_id, text, detector, resolver=resolver, session_id=session_id
    )
    payload = engine.finalize(request_id)
    restored = engine.restore(request_id, response_for(payload))
```

## 연락처 경계

브랜치의 기존·확장 전화번호 전체 일치 검사와 정규화를 사용한다. 점, 하이픈, 공백 구분을 정규화한 번호가 동일하면 같은 기기 토큰을 쓴다. `roundtrip`은 스냅샷 안의 원래 표기를 살리고 `restore`는 기존 엔진의 등록된 대표 표기 정책을 따른다.

Python 운영 경로는 결합 탐지기, 수동 검토, 발급·재사용할 전송문과 생성 응답의 검사에서 동일한 확장 연락처 규칙을 사용한다. 원문을 놓친 전송문과 구형 DB의 캐시 전송문은 차단하고, 수동으로 수정한 이름 목록에 전화번호를 쓰지 않아도 연락처를 다시 잡는다. 이 검증은 합성 문장과 임시 파일 SQLite에서 실행한다.

고정 커밋 탐지기는 이전 실험을 비교하는 모델 입력을 제공한다. 발급·검사·복원에는 현재 Python 엔진을 그대로 사용한다. 실제 대화는 `python -m scripts.chat talk --combined --ner-dir models/korean-pii-ner --link-context --link-e5-dir models/multilingual-e5-small`로 실행한다. E5와 로컬 Qwen 서버가 필요하다.

### KLUE 사람·기관 탐지기 대조

`combined-klue-fp32`는 이름·기관 탐지기만 교체하는 벤치마크 옵션이다. Bespin KLUE-RoBERTa-base-NER의 `PS`는 사람, `OG`는 기관으로 매핑한다. 나머지 라벨은 비교군과 같은 결합 탐지 단계에서 제외한다. 입력 분할, 별칭 처리, 전화·메일 규칙, 저장 시 정규화 및 전송·복원 검사는 기존 결합 FP32와 공유한다. 모델, 구성과 토크나이저는 [제작자 고정 리비전](https://huggingface.co/bespin-global/klue-roberta-base-ner/tree/daa637dd049e84c4de093f195736cd96738d0c27)에서 받는다. 모델 배포 라이선스는 CC BY-NC 4.0이다.

AI 디렉터리에서 실행한다. 내보내기 도구는 원본 파일의 Git blob과 가중치 SHA-256을 확인한다. CPU ONNX 그래프는 같은 폴더의 원본 safetensors 가중치를 참조한다. 토크나이저와 모델 해시는 `manifest.json`에 기록한다. Docker로 전체 파이프라인을 평가할 때는 이 디렉터리 전체를 해당 실행의 NER 경로에 읽기 전용으로 연결한다.

```sh
python -m benchmark.export_klue_ner ../../models/klue-ner-eval
PYTHONPATH=. python evaluation/pipeline-selection/evaluate_detection_120.py --ner-dir ../../models/korean-pii-ner --klue-dir ../../models/klue-ner-eval --out evaluation/pipeline-selection/detection-klue-120.json
```

기존 합성 일기 120건에서 모델을 1회 별도 예열한 다음 ONNX Runtime CPU 1스레드로 각 일기를 1회 처리했다. 원문과 정답, 조사·호칭 처리 옵션은 고정했다. 표에서 ‘전체 보호’는 유형에 관계없이 정답 표기의 모든 글자가 하나 이상의 예측 구간으로 덮인 경우다. ‘정확’은 유형과 시작·끝 위치까지 일치해야 한다. 이 단계는 등록 별칭 보완, 지칭 14개 보완, 동일인 추론, 전송 여부 결정 전이다. [모델 해시·일기별 예측 구간·채점 결과](../evaluation/pipeline-selection/detection-klue-120.json)

| CPU 탐지기 | 사람 정확 / 전체 보호 (108개) | 기관 정확 / 전체 보호 (30개) | 전화·메일 정확 (17개) | 일부 또는 전부 누락된 일기 | 정답 위치와 완전히 떨어진 추가 탐지 | 탐지 p50 / p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 결합 KoELECTRA FP32 | 92 / 94 | 5 / 8 | 17 | 29 | 13 | 25.3 / 40.4 ms |
| 결합 KLUE-RoBERTa-base FP32 | 65 / 73 | 0 / 1 | 17 | 50 | 1 | 151.5 / 210.9 ms |

기관 30개 중 한 글자도 찾지 못한 표기는 18→27개, 부분만 찾은 표기는 4→2개였다. 기존 4B 경로에서 노출됐던 신규 조직과 별명 등 5개 표기는 KLUE의 직접 탐지만으로도 완전히 덮이지 않았다. 이름이나 기관 위치에 겹쳤으나 유형 또는 경계가 틀린 추가 탐지는 17→35개였다. 시간은 같은 PC에서 다른 GPU 평가가 진행되는 동안 측정한 데스크톱 CPU 탐지 시간이다.
