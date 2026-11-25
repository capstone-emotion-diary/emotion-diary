import { requireOptionalNativeModule } from 'expo';

import contract from './link-contract.json';
import type { LinkBundle, LinkPlan } from './types';
import { validateBundle, validateDecisions } from './validation';
import { BackgroundConversation, conversationTransport } from './conversation';
import { nativeStorage, createPipeline } from './background';
import type { BackgroundPipeline } from './pipeline';

import { decisionGrammar } from './grammar';
import type { NativeBackground } from './background';

type NativeIdentity = NativeBackground & {
  loadModel(
    filename: string,
    sha256: string,
  ): Promise<{
    sha256: string;
    runtime: string;
    abi: string;
  }>;
  judge(system: string, bundle: string, grammar: string): Promise<string>;
  cancel(): void;
  unload(): Promise<void>;
};

function runtime(): NativeIdentity {
  const module = requireOptionalNativeModule<NativeIdentity>('LocalIdentity');
  if (!module) {
    throw new Error(
      'Android 개발 빌드에서 LocalIdentity 모듈을 사용할 수 있습니다.',
    );
  }
  return module;
}

export const localIdentity = {
  loadModel: (filename: string, sha256: string) => {
    generation++;
    return runtime().loadModel(filename, sha256);
  },
  async decide(bundle: LinkBundle): Promise<LinkPlan[]> {
    validateBundle(bundle);
    // 입력 JSON 안의 ChatML 제어 문자가 실제 역할 토큰으로 해석되지 않게 한다.
    const encoded = JSON.stringify(bundle).replace(/</g, '\\u003c');
    const raw = await runtime().judge(
      contract.system,
      encoded,
      decisionGrammar(bundle),
    );
    return validateDecisions(JSON.parse(raw) as unknown, bundle);
  },
  cancel: () => runtime().cancel(),
  unload: async () => {
    generation++;
    await runtime().unload();
    await runtime().unloadEmbedding();
  },
};

let generation = 0;
let loading = false;

/** Headless Android entry point. Model files are provisioned by the caller. */
export async function openBackgroundPipeline(options: {
  qwenFilename: string;
  qwenSha256: string;
  embeddingHashes: {
    'e5.onnx': string;
    'e5-normalizer.model': string;
    'e5-tokenizer.model': string;
  };
  topK?: number;
}) {
  if (loading) throw new Error('identity_model_loading');
  const native = runtime();
  loading = true;
  const current = ++generation;
  const check = () => {
    if (generation !== current) throw new Error('identity_runtime_changed');
  };
  try {
    await native.loadEmbedding(options.embeddingHashes);
    check();
    await native.loadModel(options.qwenFilename, options.qwenSha256);
    check();
    return createPipeline(
      native,
      {
        encoderIdentity: `e5-android-v1:${JSON.stringify(options.embeddingHashes)}`,
        modelIdentity: `qwen-llama-b11879-v3:${options.qwenSha256}:${await native.hash(contract.system)}`,
        hash: (text) => native.hash(text),
        uuid: () => native.uuid(),
        async embed(text, query) {
          check();
          const result = await native.embed(text, query);
          check();
          return result;
        },
        async decide(bundle) {
          check();
          const result = await localIdentity.decide(bundle);
          check();
          return result;
        },
      },
      options.topK ?? 5,
    );
  } finally {
    loading = false;
  }
}

export type { LinkBundle, LinkPlan } from './types';
export type { Confirmation, Payload, Prepared, Span } from './pipeline-types';

/** Uses the same native SQLite scope as masking; no UI or account token is persisted. */
export function openBackgroundConversation(
  pipeline: BackgroundPipeline,
  options: { scope: string; server: string; token: string },
) {
  const native = runtime();
  const server = new URL(options.server).origin;
  const transport = conversationTransport(options.server, options.token);
  return new BackgroundConversation(
    nativeStorage(native),
    pipeline,
    options.scope,
    server,
    () => native.uuid(),
    transport,
  );
}
export { BackgroundConversation } from './conversation';
export type { ConversationTransport } from './conversation';
export type { ConversationStyle } from './conversation-types';
