import { BackgroundPipeline } from './pipeline.ts';
import { emptyMemory } from './pipeline-types.ts';
import { upgradeObservations } from './observations.ts';
import type {
  BackgroundRuntime,
  MemoryState,
  MemoryStorage,
  Span,
} from './pipeline-types.ts';

export type NativeBackground = {
  detectEntities(text: string): Promise<Span[]>;
  unloadEntityDetector(): Promise<void>;
  loadEmbedding(hashes: Record<string, string>): Promise<void>;
  embed(text: string, query: boolean): Promise<number[]>;
  embeddingTokenIds(text: string): Promise<number[]>;
  unloadEmbedding(): Promise<void>;
  hash(value: string): Promise<string>;
  uuid(): string;
  readMemory(
    scope: string,
  ): Promise<{ revision: number; state: string | null }>;
  compareAndSwapMemory(
    scope: string,
    revision: number,
    state: string,
  ): Promise<boolean>;
  readVector(scope: string, key: string): Promise<string | null>;
  cacheVector(scope: string, key: string, vector: string): Promise<void>;
};

export function nativeStorage(native: NativeBackground): MemoryStorage {
  return {
    async read(scope) {
      const row = await native.readMemory(scope);
      const state = row.state
        ? (JSON.parse(row.state) as MemoryState)
        : emptyMemory();
      if (state.version !== 1)
        throw new Error('unsupported_identity_memory_version');
      upgradeObservations(state);
      return { revision: row.revision, state };
    },
    compareAndSwap: (scope, revision, state) =>
      native.compareAndSwapMemory(scope, revision, JSON.stringify(state)),
    async vector(scope, key) {
      const value = await native.readVector(scope, key);
      return value ? (JSON.parse(value) as number[]) : null;
    },
    cacheVector: (scope, key, vector) =>
      native.cacheVector(scope, key, JSON.stringify(vector)),
  };
}

export function createPipeline(
  native: NativeBackground,
  runtime: BackgroundRuntime,
  topK: number,
) {
  return new BackgroundPipeline(nativeStorage(native), runtime, topK);
}
