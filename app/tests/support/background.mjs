import { randomUUID, createHash } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import { nativeStorage } from '../../modules/local-identity/background.ts';
import { BackgroundPipeline } from '../../modules/local-identity/pipeline.ts';

export function storage(path) {
  const db = new DatabaseSync(path);
  db.exec(
    'CREATE TABLE IF NOT EXISTS memory(scope TEXT PRIMARY KEY,revision INTEGER,state TEXT); CREATE TABLE IF NOT EXISTS vectors(scope TEXT,key TEXT,vector TEXT,PRIMARY KEY(scope,key));',
  );
  const native = {
    async readMemory(scope) {
      return (
        db
          .prepare('SELECT revision,state FROM memory WHERE scope=?')
          .get(scope) ?? { revision: 0, state: null }
      );
    },
    async compareAndSwapMemory(scope, revision, state) {
      db.exec('BEGIN IMMEDIATE');
      try {
        const row = db
          .prepare('SELECT revision FROM memory WHERE scope=?')
          .get(scope);
        if ((row?.revision ?? 0) !== revision) return false;
        db.prepare('INSERT OR REPLACE INTO memory VALUES (?,?,?)').run(
          scope,
          revision + 1,
          state,
        );
        db.exec('COMMIT');
        return true;
      } finally {
        if (db.isTransaction) db.exec('ROLLBACK');
      }
    },
    async readVector(scope, key) {
      return (
        db
          .prepare('SELECT vector FROM vectors WHERE scope=? AND key=?')
          .get(scope, key)?.vector ?? null
      );
    },
    async cacheVector(scope, key, value) {
      db.prepare('INSERT OR REPLACE INTO vectors VALUES (?,?,?)').run(
        scope,
        key,
        value,
      );
    },
  };
  return { db, storage: nativeStorage(native) };
}
export function pipeline(store, detectEntities, overrides = {}) {
  return new BackgroundPipeline(
    store,
    {
      encoderIdentity: 'scripted-not-e5',
      detectEntities,
      modelIdentity: 'scripted-not-qwen',
      uuid: randomUUID,
      hash: async (s) => createHash('sha256').update(s).digest('hex'),
      embed: async () => [1, 0],
      decide: async (bundle) =>
        bundle.mentions.map((m) => ({
          mentionId: m.mention_id,
          action: m.candidates.length ? 'existing' : 'new',
          entityId: m.candidates[0]?.entity_id,
          newGroup: m.mention_id,
          canonical: m.surface,
          evidence: m.surface,
        })),
      ...overrides,
    },
    5,
  );
}
