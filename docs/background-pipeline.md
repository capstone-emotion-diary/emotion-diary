# 화면 없는 로컬 대상 연결 파이프라인

PR #9의 후속 범위는 **백그라운드 로직과 파이프라인**이다. 화면, 파일 선택기, 계정 UI는
추가하지 않는다. Android 네이티브 모듈이 `app/modules/` 아래에 있는 것은 기존 Expo
모듈 배치에 따른 것이며 `App.tsx`는 수정하지 않는다.

## 호출 경계

원문을 넘기면 Android 기기에서 전화·이메일을 규칙으로 찾고, 해당 구간을 빈칸으로 둔 입력에서
한국어 KoELECTRA가 사람·기관의 위치를 찾는다. 사용자가 확인한 이름·별칭도 탐지에 사용한다.
대명사·관계 호칭은 탐지 모델이 구간을 반환하거나 사용자가 직접 가린 경우에 처리한다.
이름의 끝 글자는 탐지된 그대로 보존한다. 검토한 위치 목록을 직접 지정하는
기존 API도 지원한다. 위치 인자를 생략하거나 빈 목록을 넘기면 자동 탐지를 수행한다.
모델 자산이 없거나 탐지가 실패하면 전송문을 발급하지 않는다.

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
  '김민수와 밥을 먹었다');
// unresolved 계획이 있으면 호출자에게 전달하고 confirmation을 받아 finalize한다.
const payload = await pipeline.finalize('local-user-1', 'request-1');
// 서버에 넘기는 것은 payload뿐이다. prepared에는 원문이 들어 있다.
const original = await pipeline.roundtrip('local-user-1', 'request-1');
```

`register(scope,type,canonical,label,aliases)`는 명시적으로 확인된 기존 대상을 등록한다.
동명이인에게 별도 ID를 부여한다. 모델 판단은 provisional이며 사용자가 확인한 것처럼
승격하지 않는다. 대명사·관계 호칭은 관찰 기록에만 저장하고 영구 별칭에 넣지 않는다.
자동 경로에서는 사용자 확인을 거친 같은 유형의 두 대상에 동일 이름·별칭이 있으면
해당 표현과 그 표현을 참조한 후속 표현을 보류한다.

추론은 SQLite 쓰기 잠금 밖에서 실행한다. 추론 또는 확정 전에 대상 메모리가 바뀌면
`stale_registry_prepare_new_request`로 중단하고 새 요청 ID로 다시 준비한다. 같은 ID에
다른 입력을 넣으면 충돌한다. 완료된 요청은 재시작·재호출에도 기존 payload를 반환한다.
이전 앱에서 저장한 확정문을 보내거나 재사용할 때는 원문을 로컬 탐지기로 한 번 확인한다.
새로 찾은 이름·기관의 일부가 가려지지 않았다면 원래 토큰을 바꾸지 않고 전송을 보류하며
`legacy_masking_requires_new_request`를 반환한다. 새 요청 ID로 원문을 다시 준비한다.
이미 해당 세션에 예전 미확정 전송이 남아 전송 결과를 알 수 없다면, 새 세션에서 다시 준비한다.

## 실제 모델 자산

이름·기관용 KoELECTRA FP32와 토크나이저는 Android 빌드에 포함된다. 첫 자동 탐지에서
기기 내부의 모델을 검증해 사용한다. E5·Qwen 모델은 별도로 설치한다. 1차 판정에 사용한
가중치는 Qwen3-4B Q4_K_M이다. 모델 파일과 해시는 [검증 기록](../ai/evaluation/pipeline-selection/detector-judge-120-protocol.md)에 있다.
아래는 기존 Qwen3-1.7B 경량 구성을 재현하는 예시다. 이 **1.7B**의 고정 공식 GGUF revision에는
Q8만 있고 Q4 파일이 없으며, E5 revision에는 `model.onnx`와 PC 최적화 파일이 있다.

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
UI나 원격 원문 전송은 구현하지 않는다. `openBackgroundPipeline`은 모델 설정과 해시 형식을 검증한다.
E5는 캐시 밖의 벡터를 처음 만들 때, Qwen은 첫 동일인 판정 때 각 파일의 SHA-256을 검사한 뒤
로드한다. 사람·기관 표현이 없는 턴은 두 모델의 가중치를 열지 않고 처리할 수 있다.
Android에서 Qwen은 지원되는 물리 Vulkan GPU를 우선 사용하고 E5는 CPU에서 실행한다.
`localIdentity.getLoadedModelInfo()`는 추가 로딩 없이 현재 Qwen 핸들의 실행 정보를 반환한다.
새 파이프라인을 연 뒤 첫 Qwen 로드가 성공할 때까지, 또는 핸들을 해제하면 값은 `null`이다.
로드 후에는 `backend`, `device`, `gpuModelBytes`, `fallbackReason`으로 실제 사용한 장치와
CPU를 선택한 이유를 확인할 수 있다. [Android 런타임](android-identity-runtime.md)

1차 PC·Android 동일인 판정은 `input` 형식을 사용한다. 중복된 후보 프로필·관찰을 입력에서
묶고 모델은 후보 ID와 원문 인용을 출력한다. `legacy`를 명시하면 이전 입력을 재현한다.
`compact`를 선택하면 출력도 압축한다.
형식마다 판정기 식별자를 구분한다. Android는 세 형식 모두에서 같은 모델 지연 로딩과 판정 검증을 사용한다.

개발 예시에서 숫자만 반환하던 압축 형식(v2)은 세 표현 중 두 곳에서 다른 후보를
가리켰다. v3에서는 각 표현의 후보를 `이름#순번`으로 표시한다. 예를 들어
`["existing","강하늘#2",2]`를 받으면 해당 표현의 허용된 표지와 정확히 일치할 때만
로컬 후보 ID와 근거 구간을 복원한다. 표지는 정규화 없이 이름 앞 24개 유니코드
코드 포인트와 후보 순번으로 만들며, 전체 이름과 관계는 공통 프로필에 보존된다.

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
