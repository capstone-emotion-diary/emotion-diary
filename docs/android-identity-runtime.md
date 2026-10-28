# Android 대상 연결 런타임: 2단계

## 현재 구현 범위

Expo 로컬 모듈 `app/modules/local-identity`가 앱 내부 Qwen3 GGUF를 로드하고, 문맥과 후보
JSON을 JNI/llama.cpp에 전달한 뒤 TypeScript에서 연결 결과를 검증한다. HTTP로 원문을
보내지 않으며 원문·응답은 로그에 출력하지 않는다. 기존 PR #9의 같은 브랜치에 누적한다.

아직 일기 화면 연결, Android E5 토크나이저/실행, SQLite 대상 메모리·토큰 발급·치환 이식은
남아 있다. Android 전체 마스킹 완료를 의미하지 않는다. CI ARM64 컴파일과 실제 기기의
모델 로딩·판정·메모리/발열 검증도 구분한다.

## 실행 계약

- llama.cpp b11879 고정 커밋 `c49edf0963a76d5e78b2a7278c9bd5b71d26c84f`.
- arm64-v8a CPU, 2개 스레드, context 4096, 최대 출력 768 토큰으로 시작한다.
- Qwen3 architecture만 허용한다. Q4_K_M 1.7B는 실기 평가 후보이며 성능 보장은 아니다.
- 앱 내부 파일의 SHA-256을 로딩 전에 검사한다. 승인 해시는 호출자가 관리한다.
- 실제 입력 토큰 수와 출력 예산을 함께 검사한다. context 초과 시 잘라내지 않고 실패한다.
- JSON grammar로 출력 형태를 제한한 뒤 후보 ID·멘션 연결·근거를 다시 검증한다.
- busy 호출 거부, 추론 취소, 120초 제한, 모델 해제를 제공한다. 여러 판정에서 모델을 재사용한다.
- UTF-8 byte 배열로 JNI를 통과시킨다. Python 코드 포인트와 JS UTF-16의 차이는
  `codePointToUtf16`로 처리하며 이모지를 포함한 테스트를 둔다.
- 프롬프트 JSON은 Python SYSTEM과 동일한지 CI에서 검사한다.
- 문법적으로 유효한 JSON이나 원문 근거 조각이 의미적 동일인 판정을 보장하지는 않는다.

## 모델 준비

PC의 `ai/`에서:

```powershell
python -m scripts.setup_local_model --model-only --size 1.7B --quant Q4_K_M
python -m scripts.setup_embedding --variant arm64
```

Q4와 ARM 파일은 고정 revision의 공식 Hugging Face LFS 메타데이터에서 SHA-256을 확인하고
다운로드한 바이트를 검증한다. 해당 revision에 파일이 없으면 명시적으로 실패한다.
ARM 자산은 별도 폴더에 저장하여 PC manifest를 덮어쓰지 않는다.
`--variant portable`은 범용 model.onnx 준비 경로이며 속도/메모리 최적화는 아니다.
자산 준비가 가능하다는 것과 실제 Android E5 실행 검증은 구분한다.

## 개발 빌드와 사용

`app/`에서 `npm ci`, `npx expo prebuild --platform android --no-install`,
`npx expo run:android`로 개발 빌드를 만든다. Expo Go에서는 사용할 수 없다.
모델 가중치는 앱/저장소에 포함하지 않는다.

개발용으로 앱 내부 `files/identity-models/`에 검증된 GGUF를 준비해야 한다.
다운로드/SAF 가져오기 화면은 후속이다. 파일명은 영문·숫자·점·밑줄·하이픈과 .gguf만 허용한다.
파일을 준비한 뒤:

```typescript
import { localIdentity } from './modules/local-identity';

await localIdentity.loadModel('Qwen3-1.7B-Q4_K_M.gguf', approvedSha256);
const plans = await localIdentity.decide(bundle);
// plans는 연결 제안이다. Android 대상 DB 저장·토큰 치환은 후속이다.
await localIdentity.unload();
```

bundle은 Python과 같은 코드 포인트 span과 같은 유형의 상위 N개 후보를 포함한다.
`localIdentity.cancel()`로 추론을 취소한다. 오류 시 대상 ID를 임의로 선택하거나 외부 LLM으로
우회하지 않는다. 휴대폰별 메모리·발열·지연은 실기에서 측정해야 한다.

## 남은 통합

1. ARM E5와 tokenizer의 실제 Android 실행 및 PC 벡터 비교.
2. Android SQLite 대상 메모리·후보 검색·확정/보류·원문 치환과 복원.
3. 모델 가져오기 및 일기 화면, 사용자 확인 화면.
4. Qwen 0.6B/1.7B, N=3/5 평가: 오병합·미확정·후보 recall·총 지연·RAM·발열.
5. 사후 병합/분리와 서버 대표 대상 ID 동기화.
