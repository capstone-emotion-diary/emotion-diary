# 화면 없는 로컬 대상 연결 파이프라인

PR #9의 후속 범위는 **백그라운드 로직과 파이프라인**이다. 화면, 파일 선택기, 계정 UI는
추가하지 않는다. Android 네이티브 모듈이 `app/modules/` 아래에 있는 것은 기존 Expo
모듈 배치에 따른 것이며 `App.tsx`는 수정하지 않는다.

## 호출 경계

검증된 PERSON/ORGANIZATION 코드 포인트 span을 받는다. 앞단의 탐지·조사 보정은 호출자
책임이다. 전화·이메일 규칙 탐지와 제한된 대명사 보완은 파이프라인이 수행한다.

1. 사용자 scope의 SQLite 메모리와 revision을 읽는다.
2. E5 query/passage → mask mean pooling → L2 정규화로 같은 유형 후보를 검색한다.
   이름·별칭 후보를 N개 예산 안에 우선 넣고 나머지는 코사인 순서로 채운다(N 기본 5).
3. Qwen에 현재 문맥·후보를 전달하고 기존 대상/신규 그룹/미확정을 검증한다.
   요청별 grammar로 판정 수·순서·후보/선행사 ID와 원문 인용만 출력하게 제한한다.
   인용문 선택은 의미적으로 동일 인물이라는 증명이 아니다. 명시적인 새 대상 단서에
   어긋난 연결과 근거 없는 지칭은 검증 후에도 보류한다. 같은 세션의 유일한 최근 대상은
   실제 이름이 포함된 관찰 문맥과 모델 판단을 함께 요구한다.
4. prepare에는 대상과 토큰을 변경하지 않는다. 계획과 파생 벡터 캐시만 저장한다.
5. finalize는 미확정이 남으면 중단한다. 전달된 confirmation은 백그라운드 API의 명시적
   사용자 확인 입력이다. 확인을 받는 화면은 이 범위에 포함하지 않는다.
6. 확정 시 같은 대상의 토큰을 재사용하고 새 그룹당 토큰을 한 번만 발급한다.
   대상·별칭·관찰·원문 snapshot·전송 payload를 SQLite CAS 트랜잭션 하나로 기록한다.
7. `roundtrip`은 당시 각 위치의 원래 표기로 복원한다. `restore`는 호출자가 허용한
   토큰만 현재 사용자 대응표의 대표 이름으로 복원한다.

```typescript
import { openBackgroundPipeline } from '../app/modules/local-identity';

const pipeline = await openBackgroundPipeline({
  qwenFilename: 'qwen.gguf',
  qwenSha256: manifest.files['qwen.gguf'],
  embeddingHashes: {
    'e5.onnx': manifest.files['e5.onnx'],
    'e5-normalizer.model': manifest.files['e5-normalizer.model'],
    'e5-tokenizer.model': manifest.files['e5-tokenizer.model'],
  },
  topK: 5,
});
const prepared = await pipeline.prepare('local-user-1', 'request-1', 'session-1',
  '김민수와 밥을 먹었다', [{ type: 'PERSON', surface: '김민수', start: 0, end: 3 }]);
// unresolved 계획이 있으면 호출자에게 전달하고 confirmation을 받아 finalize한다.
const payload = await pipeline.finalize('local-user-1', 'request-1');
// 서버에 넘기는 것은 payload뿐이다. prepared에는 원문이 들어 있다.
const original = await pipeline.roundtrip('local-user-1', 'request-1');
```

`register(scope,type,canonical,label,aliases)`는 명시적으로 확인된 기존 대상을 등록한다.
동명이인에게 별도 ID를 부여한다. 모델 판단은 provisional이며 사용자가 확인한 것처럼
승격하지 않는다. 대명사·관계 호칭은 관찰 기록에만 저장하고 영구 별칭에 넣지 않는다.

추론은 SQLite 쓰기 잠금 밖에서 실행한다. 추론 또는 확정 전에 대상 메모리가 바뀌면
`stale_registry_prepare_new_request`로 중단하고 새 요청 ID로 다시 준비한다. 같은 ID에
다른 입력을 넣으면 충돌한다. 완료된 요청은 재시작·재호출에도 기존 payload를 반환한다.

## 실제 모델 자산

고정 공식 Qwen GGUF revision에는 Q8만 있고 Q4 파일이 없으며, E5 revision에는
`model.onnx`와 PC 최적화 파일만 있다. 존재하지 않는 파일을 배포된 자산으로 표시하지 않는다.

`ai/`에서 범용 E5와 공식 Q8을 준비한다:

```powershell
python -m scripts.setup_embedding --variant portable
python -m scripts.setup_local_model --size 1.7B
python -m pip install '.[mobile-assets]'
```

Q4가 필요하면 고정 배포 archive와 모든 실행 파일/DLL을 검증한 뒤 명시적으로 재양자화한다:

```powershell
python -m scripts.quantize_identity_model --source models/Qwen3-1.7B-Q8_0.gguf --runtime-dir vendor/llama.cpp/b11879 --runtime-archive vendor/llama-b11879-win-cpu-x64.zip --out models/Qwen3-1.7B-Q4_K_M.gguf
python -m scripts.export_android_models --e5-dir models/multilingual-e5-small-portable --gguf models/Qwen3-1.7B-Q4_K_M.gguf --out runtime/android-models
```

이는 Q8→Q4 재양자화이며 FP16→Q4나 공식 배포 Q4와 동일 품질을 보장하지 않는다.
manifest에 원본 해시·엔진·양자화 경로·출력 해시를 기록한다. 범용 E5는 ARM 최적화
모델이라는 뜻이 아니다. 파일 크기와 실제 사용 RAM은 구분해야 한다.

내보내기는 HF Unigram의 ID·점수·문자 정규화 표를 보존한다. HF Precompiled의 grapheme
처리와 Metaspace를 별도로 실행하며, 전체 문자열 NFKC로 대체하지 않는다. 한글 자모·
이모지·공백을 포함한 16개 입력에서 PC 토큰 ID와 일치하지 않으면 내보내기를 중단한다.
Android에는 SentencePiece 0.2.1과 ONNX Runtime 1.23.2를 사용한다. 앱 내부
`files/identity-models/`에 자산을 배치하는 것은 호출자/배포 계층의 책임이다. 파일 가져오기
UI나 원격 원문 전송은 구현하지 않는다. 로딩 전에 모든 자산의 SHA-256을 검사한다.

## 한계와 검증

- SQLite 데이터는 Android `noBackupFilesDir`에 저장한다. 현재 스키마는 사용자별 JSON
  상태를 CAS로 저장하며 원문 이력 포함 16 MiB를 넘으면 명시적으로 실패한다. 대규모
  장기 보관용 행 단위 마이그레이션·보존 정책은 별도다.
- 벡터 캐시는 사용자·모델 해시·query/passage·내용으로 구분하며 최대 2,048개/사용자다.
- 프로세스가 살아 있는 동안 호출하는 모듈이다. OS가 앱을 종료한 뒤 자동 실행시키는
  WorkManager 작업이나 foreground service는 추가하지 않는다.
- 사후 대상 병합·분리 및 서버 대표 ID 동기화는 기존 전송 계약에 없으므로 포함하지 않는다.
  기존 토큰과 이미 저장한 서버 기록을 자동으로 재작성하지 않는다.
- 단위 테스트의 scripted 모델은 저장·치환 경계를 검증한다. 실제 모델 정확도는
  `scripts.evaluate_linking`으로 별도 측정하며 Android ARM64 컴파일과 실기 추론도 구분한다.
- `node --test tests/*.test.mjs`: 실제 SQLite로 동명이인, 토큰 재사용, 롤백, 재시작,
  동시 요청, scope 분리, 원문 왕복, 응답 토큰 허용 범위를 검증한다.

Android 코드와 TypeScript는 네이티브 실행용 백그라운드 구현이다. PC Python CLI의 기존
파이프라인과 DB 파일은 자동 공유하지 않는다.

현재 자동 검사와 실제 모델 결과는 [2026-10-29 검증 기록](background-validation-2026-10-29.md)을 참고한다.
