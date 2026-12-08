import assert from 'node:assert/strict';
import { createHash, randomUUID } from 'node:crypto';
import test from 'node:test';

import { androidIdentityModels } from '../modules/local-identity/android-models.ts';

const sha = 'b'.repeat(64);
const vulkan = {
  sha256: sha,
  runtime: 'stub',
  abi: 'arm64-v8a',
  backend: 'vulkan',
  device: 'Fixture GPU',
  gpuModelBytes: 4096,
  fallbackReason: null,
};
const options = {
  qwenFilename: 'qwen.gguf',
  qwenSha256: sha,
  embeddingHashes: {
    'e5.onnx': sha,
    'e5-tokenizer.model': sha,
    'e5-normalizer.model': sha,
  },
};
const bundle = {
  text: '민수',
  mentions: [
    {
      mention_id: 'm1',
      surface: '민수',
      start: 0,
      end: 2,
      type: 'PERSON',
      candidates: [],
      alias_overflow: false,
    },
  ],
};
const person = [{ type: 'PERSON', surface: '민수', start: 0, end: 2 }];

function fixture() {
  const events = [];
  const rows = new Map(),
    vectors = new Map();
  const native = {
    uuid: randomUUID,
    async detectEntities() {
      events.push('detect');
      return [];
    },
    async unloadEntityDetector() {
      events.push('unload ner');
    },
    async hash(value) {
      return createHash('sha256').update(value).digest('hex');
    },
    async readMemory(scope) {
      return rows.get(scope) ?? { revision: 0, state: null };
    },
    async compareAndSwapMemory(scope, revision, state) {
      if ((rows.get(scope)?.revision ?? 0) !== revision) return false;
      rows.set(scope, { revision: revision + 1, state });
      return true;
    },
    async readVector(scope, key) {
      return vectors.get(scope + key) ?? null;
    },
    async cacheVector(scope, key, value) {
      vectors.set(scope + key, value);
    },
    async loadModel(file) {
      events.push('load ' + file);
      return { ...vulkan };
    },
    async loadEmbedding() {
      events.push('load e5');
    },
    async embed() {
      events.push('embed');
      return [1, 0];
    },
    async unload() {
      events.push('unload qwen');
    },
    async unloadEmbedding() {
      events.push('unload e5');
    },
    cancel() {
      events.push('cancel');
    },
  };
  const api = androidIdentityModels(
    () => native,
    (version) => ({
      identity: version,
      system: 'unit-test',
      async decide(_, input) {
        events.push('judge ' + version);
        return input.mentions.map((m) => ({
          mentionId: m.mention_id,
          action: 'new',
          canonical: m.surface,
          newGroup: m.mention_id,
          evidence: m.surface,
        }));
      },
    }),
  );
  return { api, native, events };
}

test('시작 시 미리 읽는 모델을 첫 판정이 기다리고 두 대화에서 재사용한다', async () => {
  const { api, native, events } = fixture();
  const started = Promise.withResolvers();
  const release = Promise.withResolvers();
  const load = native.loadModel;
  native.loadModel = async (file) => {
    started.resolve();
    await release.promise;
    return load(file);
  };
  const warming = api.preload(options);
  await started.promise;
  await api.open(options);
  const first = api.decide(bundle);
  release.resolve();
  await Promise.all([warming, first]);
  await api.open(options);
  await api.decide(bundle);
  assert.deepEqual(events, ['load qwen.gguf', 'judge input', 'judge input']);
});

test('사전 로딩 실패 후 전송 시 다시 로딩한다', async () => {
  const { api, native, events } = fixture();
  const load = native.loadModel;
  native.loadModel = async () => {
    throw new Error('identity_model_missing');
  };
  await assert.rejects(api.preload(options), /identity_model_missing/);
  native.loadModel = load;
  await api.open(options);
  await api.decide(bundle);
  assert.deepEqual(events, ['load qwen.gguf', 'judge input']);
});

test('모델은 처음 필요할 때만 준비하고 확정 요청 재시도는 추론하지 않는다', async () => {
  const { api, events } = fixture();
  assert.equal(api.getLoadedModelInfo(), null);
  const pipeline = await api.open(options);
  const contact = '메일 demo@example.com';
  await pipeline.prepare('a', 'no-name', 'today', contact, []);
  assert.equal(
    (await pipeline.finalize('a', 'no-name')).masked_text,
    '메일 [EMAIL_001]',
  );
  await pipeline.prepare('a', 'no-pii', 'today', '오늘은 일찍 잤어.', []);
  assert.equal(api.getLoadedModelInfo(), null);
  assert.deepEqual(events, ['detect', 'detect']);
  await pipeline.prepare('a', 'person', 'today', '민수', person);
  await pipeline.finalize('a', 'person');
  assert.deepEqual(api.getLoadedModelInfo(), vulkan);
  await pipeline.prepare('a', 'person', 'today', '민수', person);
  assert.deepEqual(events, [
    'detect',
    'detect',
    'load qwen.gguf',
    'judge input',
  ]);
  await pipeline.prepare('a', 'next', 'today', '민수', person);
  assert.equal(events.filter((x) => x === 'load e5').length, 1);
  assert.equal(events.filter((x) => x === 'load qwen.gguf').length, 1);
  // A bare name without a previous turn has no identity evidence.
  assert.equal(events.filter((x) => x === 'judge input').length, 1);
});

test('중복 열기·교체·해제 후에는 이전 모델 핸들이 새 모델로 판정할 수 없다', async () => {
  const { api, events } = fixture();
  const prior = api.open(options);
  await assert.rejects(api.open(options), /identity_model_loading/);
  const first = await prior;
  const second = await api.open({
    ...options,
    qwenFilename: 'second.gguf',
    wireFormat: 'compact',
  });
  await assert.rejects(
    first.prepare('a', 'first', 'day', '민수', person),
    /identity_runtime_changed/,
  );
  await Promise.all([api.decide(bundle), api.decide(bundle)]);
  assert.deepEqual(events, [
    'load second.gguf',
    'judge compact',
    'judge compact',
  ]);
  await api.unload();
  await assert.rejects(
    second.prepare('a', 'second', 'day', '민수', person),
    /identity_runtime_changed/,
  );
  assert.ok(events.includes('unload qwen'));
  assert.ok(events.includes('unload e5'));
});

test('자산 검사 실패 시 판정하지 않고 같은 요청을 다시 시도할 수 있다', async () => {
  const { api, native, events } = fixture();
  const pipeline = await api.open(options);
  const load = native.loadModel;
  native.loadModel = async () => {
    throw new Error('identity_model_checksum_mismatch');
  };
  await assert.rejects(
    pipeline.prepare('a', 'retry', 'day', '민수', person),
    /identity_model_checksum_mismatch/,
  );
  assert.equal(api.getLoadedModelInfo(), null);
  assert.deepEqual(events, []);
  native.loadModel = load;
  await pipeline.prepare('a', 'retry', 'day', '민수', person);
  assert.deepEqual(events, ['load qwen.gguf', 'judge input']);
  await pipeline.register('a', 'PERSON', '민수', '동창');
  const embed = native.loadEmbedding;
  native.loadEmbedding = async () => {
    throw new Error('embedding_checksum_mismatch');
  };
  await assert.rejects(
    pipeline.prepare('a', 'embed-retry', 'day', '민수', person),
    /embedding_checksum_mismatch/,
  );
  native.loadEmbedding = embed;
  await pipeline.prepare('a', 'embed-retry', 'day', '민수', person);
  assert.equal(events.filter((e) => e === 'load e5').length, 1);
});

test('로딩 중 교체·취소하면 대기 중이던 판정을 시작하지 않는다', async () => {
  const { api, native, events } = fixture();
  await api.open(options);
  const started = Promise.withResolvers(),
    release = Promise.withResolvers();
  native.loadModel = async () => {
    started.resolve();
    await release.promise;
    return { ...vulkan };
  };
  const pending = api.decide(bundle);
  await started.promise;
  api.cancel();
  release.resolve();
  await assert.rejects(pending, /identity_cancelled_or_timeout/);
  assert.deepEqual(events, ['cancel']);
  await api.decide(bundle);
  assert.deepEqual(events, ['cancel', 'judge input']);
  const unloading = Promise.withResolvers(),
    unloaded = Promise.withResolvers();
  native.unload = async () => {
    unloading.resolve();
    await unloaded.promise;
    events.push('unloaded');
  };
  const closed = api.unload();
  await unloading.promise;
  const next = await api.open({ ...options, wireFormat: 'compact' });
  const nextJudge = next.prepare('a', 'new', 'day', '민수', person);
  unloaded.resolve();
  await Promise.all([closed, nextJudge]);
  assert.ok(events.indexOf('unloaded') < events.indexOf('judge compact'));
});

test('잘못된 모델 설정은 모델 파일을 열기 전에 거부한다', async () => {
  const { api, events } = fixture();
  await assert.rejects(
    api.open({ ...options, qwenFilename: '../x.gguf' }),
    /invalid_model_filename/,
  );
  await assert.rejects(
    api.open({ ...options, qwenSha256: 'wrong' }),
    /invalid_model_sha256/,
  );
  await assert.rejects(
    api.open({ ...options, embeddingHashes: { 'e5.onnx': sha } }),
    /invalid_embedding_manifest/,
  );
  assert.deepEqual(events, []);
});

test('원문 경로는 NER 실패를 재시도하고 실명·기관 범위를 같은 파이프라인에서 확정한다', async () => {
  const { api, native, events } = fixture();
  const p = await api.open(options);
  const text = '🎵김민아와 단풍공방에 갔다.';
  native.detectEntities = async () => {
    throw new Error('ner_assets_missing');
  };
  await assert.rejects(
    p.prepare('a', 'raw', 'day', text, []),
    /ner_assets_missing/,
  );
  assert.deepEqual(events, []);
  let calls = 0;
  native.detectEntities = async (view) => {
    calls++;
    assert.equal(view, text);
    return [
      { type: 'PERSON', surface: '김민아', start: 1, end: 4 },
      { type: 'ORGANIZATION', surface: '단풍공방', start: 6, end: 10 },
    ];
  };
  await p.prepare('a', 'raw', 'day', text);
  assert.equal(
    (await p.finalize('a', 'raw')).masked_text,
    '🎵[PERSON_001]와 [ORG_001]에 갔다.',
  );
  await p.prepare('a', 'raw', 'day', text, []);
  assert.equal(calls, 1);
  assert.deepEqual(events, ['load qwen.gguf', 'judge input']);
});

test('직접 모델을 열면 즉시 검증하고 이후 판정에서 같은 모델을 다시 열지 않는다', async () => {
  const { api, events } = fixture();
  const old = await api.open(options);
  const loaded = await api.loadModel('review.gguf', sha);
  assert.deepEqual(loaded, vulkan);
  loaded.device = 'changed';
  assert.deepEqual(api.getLoadedModelInfo(), vulkan);
  await assert.rejects(
    old.prepare('a', 'stale', 'day', '민수', person),
    /identity_runtime_changed/,
  );
  await api.decide(bundle, 'compact');
  assert.deepEqual(events, ['load review.gguf', 'judge compact']);
});

test('교체 중인 핸들은 이전 로드 결과를 노출하지 않고 CPU 선택 근거도 보존한다', async () => {
  const { api, native } = fixture();
  await api.loadModel('first.gguf', sha);
  const started = Promise.withResolvers();
  const release = Promise.withResolvers();
  native.loadModel = async () => {
    started.resolve();
    await release.promise;
    return { ...vulkan };
  };
  const superseded = api.loadModel('second.gguf', sha);
  assert.equal(api.getLoadedModelInfo(), null);
  await started.promise;
  await api.open(options);
  release.resolve();
  await assert.rejects(superseded, /identity_runtime_changed/);
  assert.equal(api.getLoadedModelInfo(), null);

  const cpu = {
    ...vulkan,
    backend: 'cpu',
    device: 'Fixture CPU',
    gpuModelBytes: 0,
    fallbackReason: 'no_supported_physical_vulkan_gpu',
  };
  native.loadModel = async () => ({ ...cpu });
  await api.decide(bundle);
  assert.deepEqual(api.getLoadedModelInfo(), cpu);
  const closing = api.unload();
  assert.equal(api.getLoadedModelInfo(), null);
  await closing;
  assert.equal(api.getLoadedModelInfo(), null);
});
