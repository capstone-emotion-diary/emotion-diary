import test from 'node:test';
import assert from 'node:assert/strict';
import {
  readDirectory,
  reviewDirectoryEntry,
} from '../modules/local-identity/people.ts';
import { emptyMemory } from '../modules/local-identity/pipeline-types.ts';
import { storage } from './support/background.mjs';

test('review and split preserve sent snapshots and other account and server registries', async () => {
  const { storage: db } = storage(':memory:');
  const server = 'https://example.test';
  const state = emptyMemory();
  const observed = (sessionId, requestId, surface) => ({
    sessionId,
    requestId,
    mentionId: 'm1',
    surface,
    context: surface + '의 이야기',
    evidence: surface,
    source: 'model_predicted',
  });
  const entity = (id, token, observations) => ({
    id,
    token,
    type: 'PERSON',
    status: 'provisional',
    canonical: observations[0].surface,
    label: '사람',
    aliases: observations.map(({ surface }) => ({
      surface,
      source: 'model_predicted',
    })),
    observations,
  });
  const one = observed('session-a', 'r1', '수민'),
    two = observed('session-a', 'r2', '수민이'),
    foreign = observed('session-b', 'r3', '다른 이름');
  state.entities = [
    entity('one', '[PERSON_001]', [one, two]),
    entity('two', '[PERSON_002]', [foreign]),
  ];
  state.counters = { PERSON: 2 };
  const session = {
    bindings: { '[PERSON_001]': { entityId: 'one', canonical: '수민' } },
    outbox: {},
    status: 'active',
    revision: 1,
  };
  state.conversation = {
    registryId: 'saved',
    servers: {
      [server]: { sessions: { 'session-a': session }, creations: {} },
      'https://other.test': {
        sessions: { 'session-b': session },
        creations: {},
      },
    },
  };
  state.requests = [
    {
      finalized: {
        snapshot: [
          {
            mentionId: 'm1',
            token: '[PERSON_001]',
            entityId: 'one',
            surface: '수민이',
          },
        ],
      },
    },
  ];
  await db.compareAndSwap('owner', 0, state);
  assert.deepEqual(
    (await readDirectory(db, 'other-account', server)).entries,
    [],
  );
  const before = await readDirectory(db, 'owner', server);
  assert.deepEqual(
    before.entries.map((e) => e.id),
    ['one'],
  );
  await assert.rejects(
    reviewDirectoryEntry(
      db,
      'owner',
      server,
      'two',
      before.version,
      { action: 'confirm' },
      () => '',
    ),
    /directory_changed/,
  );
  await reviewDirectoryEntry(
    db,
    'owner',
    server,
    'one',
    before.version,
    { action: 'split', requestId: 'r2', mentionId: 'm1' },
    () => 'split-id',
  );
  const after = await db.read('owner');
  assert.deepEqual(after.state.requests, state.requests);
  assert.deepEqual(after.state.conversation, state.conversation);
  assert.equal(after.state.entities[0].token, '[PERSON_001]');
  assert.deepEqual(
    after.state.entities[0].aliases.map((a) => a.surface),
    ['수민'],
  );
  assert.equal(after.state.entities[2].token, '[PERSON_003]');
  assert.equal(after.state.entities[2].canonical, '수민이');
  assert.equal(
    after.state.entities[2].observations[0].source,
    'user_confirmed',
  );
  await assert.rejects(
    reviewDirectoryEntry(
      db,
      'owner',
      server,
      'one',
      before.version,
      { action: 'confirm' },
      () => '',
    ),
    /directory_changed/,
  );
  await reviewDirectoryEntry(
    db,
    'owner',
    server,
    'one',
    after.state.entityRevision,
    { action: 'confirm' },
    () => '',
  );
  assert.equal((await db.read('owner')).state.entities[0].status, 'confirmed');
});
