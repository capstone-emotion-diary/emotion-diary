import { identifySamePeople } from './person-memory.ts';
import { personReference, verifyPersonChoices } from './person-context.ts';
import { createPipeline } from './background.ts';
import type { NativeBackground } from './background.ts';
import type { LinkBundle, LinkPlan } from './types.ts';

export type QwenModelInfo = Readonly<
  { sha256: string; runtime: string; abi: string; device: string } & (
    | { backend: 'vulkan'; gpuModelBytes: number; fallbackReason: null }
    | {
        backend: 'cpu';
        gpuModelBytes: 0;
        fallbackReason:
          | 'vulkan_build_disabled'
          | 'vulkan_loader_below_1_2'
          | 'no_supported_physical_vulkan_gpu';
      }
  )
>;

export type NativeIdentity = NativeBackground & {
  loadModel(filename: string, sha256: string): Promise<QwenModelInfo>;
  judge(system: string, bundle: string, grammar: string): Promise<string>;
  cancel(): void;
  unload(): Promise<void>;
};

export type IdentityFormat = 'legacy' | 'input' | 'compact';
const DEFAULT_FORMAT: IdentityFormat = 'input';
export type PipelineOptions = {
  qwenFilename: string;
  qwenSha256: string;
  embeddingHashes: {
    'e5.onnx': string;
    'e5-normalizer.model': string;
    'e5-tokenizer.model': string;
  };
  topK?: number;
  wireFormat?: IdentityFormat;
};

export type JudgeContract = {
  identity: string;
  system: string;
  decide(native: NativeIdentity, bundle: LinkBundle): Promise<LinkPlan[]>;
};

// Native load, inference and unload share mutable state. Each model has its own
// queue so a replacement cannot overtake an in-flight load or start mid-inference.
function modelQueue() {
  let tail = Promise.resolve();
  return function enqueue<T>(action: () => Promise<T>) {
    const result = tail.then(action);
    tail = result.then(
      () => {},
      () => {},
    );
    return result;
  };
}

function loadOnce<T>(load: () => Promise<T>) {
  let ready: { value: T } | undefined;
  return {
    async load() {
      if (!ready) ready = { value: await load() };
      return ready.value;
    },
    get value() {
      return ready?.value ?? null;
    },
  };
}

function validateModelOptions(options: PipelineOptions) {
  if (!/^[A-Za-z0-9_.-]+\.gguf$/.test(options.qwenFilename)) {
    throw new Error('invalid_model_filename');
  }
  const digest = /^[a-f0-9]{64}$/i;
  if (!digest.test(options.qwenSha256)) throw new Error('invalid_model_sha256');
  const files = [
    'e5.onnx',
    'e5-normalizer.model',
    'e5-tokenizer.model',
  ] as const;
  if (
    !options.embeddingHashes ||
    Object.keys(options.embeddingHashes).length !== files.length ||
    files.some(
      (file) =>
        !Object.prototype.hasOwnProperty.call(options.embeddingHashes, file),
    )
  ) {
    throw new Error('invalid_embedding_manifest');
  }
  if (files.some((file) => !digest.test(options.embeddingHashes[file]))) {
    throw new Error('invalid_model_sha256');
  }
}

/** Coordinates the native models across all Android handles, including the low-level API. */
export function androidIdentityModels(
  getNative: () => NativeIdentity,
  contractFor: (format: IdentityFormat) => JudgeContract,
) {
  const withQwen = modelQueue();
  const withE5 = modelQueue();
  const withNER = modelQueue();
  let generation = 0;
  let cancellation = 0;
  let opening = false;
  let activeQwen: ReturnType<typeof loadOnce<QwenModelInfo>> | undefined;
  let qwenKey: string | undefined;
  let activeFormat: IdentityFormat | undefined;
  function modelKey(filename: string, sha256: string) {
    return filename + ':' + sha256.toLowerCase();
  }
  function selectQwen(filename: string, sha256: string) {
    const key = modelKey(filename, sha256);
    if (!activeQwen || qwenKey !== key) {
      activeQwen = loadOnce(() => getNative().loadModel(filename, sha256));
      qwenKey = key;
    }
    return activeQwen;
  }
  function check(current: number) {
    if (current !== generation) throw new Error('identity_runtime_changed');
  }

  function decide(
    bundle: LinkBundle,
    current: number,
    contract: JudgeContract,
    forDiary = false,
    previousTurn?: string,
  ) {
    const native = getNative();
    const request = cancellation;
    const checkRequest = () => {
      check(current);
      if (request !== cancellation)
        throw new Error('identity_cancelled_or_timeout');
    };
    return withQwen(async () => {
      checkRequest();
      await activeQwen?.load();
      checkRequest();
      // A single named person with matching profiles can go straight to the
      // contextual judge. Multi-mention inputs still need antecedent resolution.
      const [only] = bundle.mentions;
      const direct =
        forDiary &&
        bundle.mentions.length === 1 &&
        only.type === 'PERSON' &&
        !personReference.test(only.surface) &&
        only.candidates.some((c) => c.alias_match);
      const result: LinkPlan[] = direct
        ? [
            {
              mentionId: only.mention_id,
              action: 'new',
              canonical: only.surface,
              evidence: only.surface,
            },
          ]
        : await contract.decide(native, bundle);
      checkRequest();
      if (forDiary) {
        await verifyPersonChoices(
          bundle,
          result,
          async (system, prompt, grammar) => {
            checkRequest();
            const raw = await native.judge(system, prompt, grammar);
            checkRequest();
            return raw;
          },
          previousTurn,
        );
      }
      return result;
    });
  }

  async function open(options: PipelineOptions) {
    if (opening) throw new Error('identity_model_loading');
    validateModelOptions(options);
    const native = getNative();
    const { qwenFilename, qwenSha256, wireFormat } = options;
    const hashes = { ...options.embeddingHashes };
    const contract = contractFor(wireFormat ?? DEFAULT_FORMAT);
    const previous = generation;
    const current = previous + 1;
    opening = true;
    try {
      const modelIdentity = `${contract.identity}:context-review-v2:${qwenSha256}:${await native.hash(contract.system)}`;
      check(previous);
      const loadE5 = loadOnce(() => native.loadEmbedding(hashes));
      const pipeline = createPipeline(
        native,
        {
          encoderIdentity: `e5-android-v1:${JSON.stringify(hashes)}`,
          modelIdentity,
          hash: (text) => native.hash(text),
          uuid: () => native.uuid(),
          detectEntities: (text) =>
            withNER(async () => {
              check(current);
              const spans = await native.detectEntities(text);
              check(current);
              return spans;
            }),
          embed: (text, query) =>
            withE5(async () => {
              check(current);
              await loadE5.load();
              check(current);
              const result = await native.embed(text, query);
              check(current);
              return result;
            }),
          identifySamePeople: (bundle, historical) => {
            const request = cancellation;
            return identifySamePeople(
              bundle,
              (system, prompt, grammar) =>
                withQwen(async () => {
                  check(current);
                  if (request !== cancellation)
                    throw new Error('identity_cancelled_or_timeout');
                  await activeQwen?.load();
                  const answer = await native.judge(system, prompt, grammar);
                  check(current);
                  if (request !== cancellation)
                    throw new Error('identity_cancelled_or_timeout');
                  return answer;
                }),
              historical,
            );
          },
          decide: (bundle, previousTurn) =>
            decide(bundle, current, contract, true, previousTurn),
        },
        options.topK ?? 5,
      );
      generation = current;
      selectQwen(qwenFilename, qwenSha256);
      activeFormat = wireFormat;
      return pipeline;
    } finally {
      opening = false;
    }
  }

  return {
    open,
    async preload(options: PipelineOptions) {
      validateModelOptions(options);
      // Startup may race with a caller that has already selected another model.
      if (
        activeQwen &&
        qwenKey !== modelKey(options.qwenFilename, options.qwenSha256)
      )
        return;
      const slot = selectQwen(options.qwenFilename, options.qwenSha256);
      await withQwen(async () => {
        if (slot === activeQwen) await slot.load();
      });
    },
    detectEntities: (text: string) =>
      withNER(() => getNative().detectEntities(text)),
    getLoadedModelInfo(): QwenModelInfo | null {
      const info = activeQwen?.value;
      return info ? { ...info } : null;
    },
    loadModel(filename: string, sha256: string) {
      const current = ++generation;
      // An explicit replacement revalidates the file, even for the same key.
      activeQwen = undefined;
      const slot = selectQwen(filename, sha256);
      activeFormat = undefined;
      return withQwen(async () => {
        check(current);
        const result = await slot.load();
        check(current);
        return { ...result };
      });
    },
    decide(bundle: LinkBundle, format?: IdentityFormat) {
      if (opening) throw new Error('identity_model_loading');
      return decide(
        bundle,
        generation,
        contractFor(format ?? activeFormat ?? DEFAULT_FORMAT),
      );
    },
    cancel() {
      cancellation++;
      getNative().cancel();
    },
    async unload() {
      generation++;
      activeQwen = undefined;
      activeFormat = undefined;
      const native = getNative();
      // A judge may be inside JNI; requesting cancellation can't wait for the queue.
      native.cancel();
      await Promise.all([
        withQwen(() => native.unload()),
        withE5(() => native.unloadEmbedding()),
        withNER(() => native.unloadEntityDetector()),
      ]);
    },
  };
}
