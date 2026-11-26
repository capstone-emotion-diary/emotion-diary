// A test-only Expo entry point. The regular application never imports this file.
import { registerRootComponent, requireNativeModule } from 'expo';
import { useEffect, useState } from 'react';
import { Text } from 'react-native';

import {
  openBackgroundPipeline,
  localIdentity,
  localGeneralization,
} from '../../modules/local-identity';
import type {
  NativeIdentity,
  PipelineOptions,
} from '../../modules/local-identity/android-models';
import { nativeStorage } from '../../modules/local-identity/background';
import { BackgroundConversation } from '../../modules/local-identity/conversation';
import type { TurnBody } from '../../modules/local-identity/conversation-types';
import {
  createLocalGeneralizer,
  type GeneralizationRuntime,
  type LocalGeneralizer,
} from '../../modules/local-identity/generalization';
import manifest from '../../modules/local-identity/android/src/main/assets/generalization-assets.json';
import fixtures from '../fixtures/device-generalization-cases.json';

const endpoint = 'http://127.0.0.1:18764'; // forwarded by adb reverse to the test runner
type Probe = (typeof fixtures)[number];
type Mode = 'mask-only' | 'generalize';
type Native = NativeIdentity & {
  classifyGeneralization: GeneralizationRuntime['classify'];
  cleanGeneralization: GeneralizationRuntime['clean'];
};
type Config = {
  cases: string[];
  warmRuns: number;
  modes: Mode[];
  options: PipelineOptions;
};
type Pipeline = Awaited<ReturnType<typeof openBackgroundPipeline>>;

async function post(path: string, body: unknown) {
  const response = await fetch(endpoint + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error('device_report_failed');
}

async function sample(
  native: Native,
  pipeline: Pipeline,
  probe: Probe,
  mode: Mode,
  iteration: number,
) {
  const scope = 'bench-' + native.uuid();
  const sid = native.uuid();
  const rid = native.uuid();
  // A fresh request cannot hit prior output or vector caches. Identical seed
  // profiles make E5 candidate retrieval part of the timed named cases.
  const names = ['한지우', '윤서진', '박도윤'];
  for (const name of names) {
    await pipeline.register(scope, 'PERSON', name, '기존에 등록한 지인');
  }
  const classify: { score: number; ms: number; truncated: boolean }[] = [];
  const cleanMs: number[] = [];
  let masked: string | null = null;
  let outgoing: string | null = null;
  let start = 0;
  let ready: number | null = null;
  let prepared: number | null = null;
  const reachedTransport = new Error('benchmark_reached_transport');
  const runtime = createLocalGeneralizer({
    identity: manifest.identity,
    async classify(piece) {
      const t = performance.now();
      const decision = await native.classifyGeneralization(piece);
      classify.push({ ...decision, ms: performance.now() - t });
      return decision;
    },
    async clean(piece) {
      const t = performance.now();
      try {
        return await native.cleanGeneralization(piece);
      } finally {
        cleanMs.push(performance.now() - t);
      }
    },
  });
  const generalizer: LocalGeneralizer = {
    identity:
      mode === 'mask-only' ? 'device-benchmark-mask-only' : runtime.identity,
    async protect(payload) {
      masked = payload.masked_text;
      return mode === 'mask-only' ? payload : runtime.protect(payload);
    },
  };
  // Exercise production prepare/finalize/outbox validation. Only the network boundary
  // is replaced. Nothing from the synthetic conversation is uploaded to a real server.
  const chat = new BackgroundConversation(
    nativeStorage(native),
    pipeline,
    scope,
    endpoint,
    () => native.uuid(),
    async (method, path, body) => {
      if (method === 'POST' && path === '/v1/conversations') {
        return { session_id: sid, status: 'active', revision: 0 };
      }
      if (method === 'POST' && path === `/v1/conversations/${sid}/turns`) {
        ready = performance.now() - start;
        outgoing = (body as TurnBody).message.masked_text;
        throw reachedTransport;
      }
      throw new Error('unexpected_benchmark_transport_request');
    },
    generalizer,
  );
  let error: string | null = null;
  await chat.create(native.uuid());
  start = performance.now();
  try {
    await chat.prepare(sid, rid, probe.text);
    prepared = performance.now() - start;
    await chat.finalizeAndSend(sid, rid, [], false);
  } catch (e) {
    if (e !== reachedTransport)
      error = e instanceof Error ? e.message : String(e);
  }
  return {
    caseId: probe.id,
    mode,
    iteration,
    registeredPeople: names.length,
    localModelsCold: iteration === 0,
    status: ready !== null && !error ? 'ready' : 'blocked',
    error,
    readyMs: ready,
    prepareMs: prepared,
    elapsedMs: performance.now() - start,
    source: probe.text,
    masked,
    outgoing,
    classify,
    cleanMs,
    qwen: localIdentity.getLoadedModelInfo(),
    cleanerPlacement: await localGeneralization.getCleanerPlacement(),
    expectedFacts: probe.expectedFacts,
    forbiddenReversals: probe.forbiddenReversals,
  };
}

async function run(status: (text: string) => void) {
  const response = await fetch(endpoint + '/config');
  if (!response.ok) throw new Error('benchmark_config_missing');
  const config: Config = await response.json();
  const native = requireNativeModule<Native>('LocalIdentity');
  const selected = fixtures.filter((f) => config.cases.includes(f.id));
  if (
    !selected.length ||
    selected.length !== config.cases.length ||
    !Number.isInteger(config.warmRuns) ||
    config.warmRuns < 1 ||
    config.warmRuns > 10
  ) {
    throw new Error('invalid_benchmark_config');
  }
  for (const [i, probe] of selected.entries()) {
    const modes = i % 2 === 0 ? config.modes : [...config.modes].reverse();
    for (const mode of modes) {
      await localIdentity.unload();
      await localGeneralization.unload();
      const pipeline = await openBackgroundPipeline(config.options);
      for (let j = 0; j <= config.warmRuns; j++) {
        status(`${probe.id} / ${mode} / ${j}`);
        await post('/sample', await sample(native, pipeline, probe, mode, j));
      }
    }
  }
  await localIdentity.unload();
  await localGeneralization.unload();
  await post('/done', {});
  status('Finished');
}

let running: Promise<void> | undefined;
function Benchmark() {
  const [status, setStatus] = useState('Preparing');
  useEffect(() => {
    running ??= run(setStatus).catch(async (e) => {
      const message = e instanceof Error ? e.message : String(e);
      setStatus(message);
      await post('/error', { message });
    });
  }, []);
  return <Text>{status}</Text>;
}
registerRootComponent(Benchmark);
