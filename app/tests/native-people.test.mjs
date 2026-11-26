import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import test from 'node:test';

import { BackgroundConversation } from '../modules/local-identity/conversation.ts';
import { readStoredPeople } from '../modules/local-identity/people.ts';
import { emptyMemory } from '../modules/local-identity/pipeline-types.ts';
import { pipeline, storage } from './support/background.mjs';

const origin = 'https://first.example.test';
const otherOrigin = 'https://second.example.test';
const account = 'account_demo';

test('native people reads only locally finalized, account-owned masking data', async (t) => {
  const { db, storage: local } = storage(':memory:');
  t.after(() => db.close());
  const masking = pipeline(local);
  const conversation = new BackgroundConversation(
    local,
    masking,
    account,
    origin,
    randomUUID,
    async (method, path) => {
      assert.equal(method, 'POST');
      assert.equal(path, '/v1/conversations');
      return { session_id: 'actual-session', status: 'active', revision: 0 };
    },
  );
  const sid = await conversation.create('new-session');
  const text = '민수와 푸른학교에서 만났다. 연락은 010-2345-6789.';
  const spans = [
    { type: 'PERSON', surface: '민수', start: 0, end: 2 },
    { type: 'ORGANIZATION', surface: '푸른학교', start: 4, end: 8 },
  ];
  const prepared = await conversation.prepare(sid, 'new-turn', text, spans);
  assert.deepEqual(await readStoredPeople(local, origin, account), []);
  await masking.finalize(account, 'new-turn', [
    { mentionId: prepared.spans[0].mentionId, action: 'new' },
  ]);

  const before = await local.read(account);
  const people = await readStoredPeople(local, origin, account);
  assert.deepEqual(
    people.map(({ type, name, status }) => [type, name, status]),
    [
      ['PERSON', '민수', 'confirmed'],
      ['ORGANIZATION', '푸른학교', 'provisional'],
      ['PHONE', '010-2345-6789', 'confirmed'],
    ],
  );
  for (const person of people)
    assert.deepEqual(Object.keys(person).sort(), [
      'aliases',
      'id',
      'name',
      'status',
      'token',
      'type',
    ]);
  assert.deepEqual(
    await readStoredPeople(local, origin, 'another-account'),
    [],
  );
  assert.deepEqual(await readStoredPeople(local, otherOrigin, account), []);
  assert.deepEqual(await local.read(account), before);
});

test('rows do not expose names or aliases observed only under a different server', async (t) => {
  const { db, storage: local } = storage(':memory:');
  t.after(() => db.close());
  const state = emptyMemory();
  const session = { status: 'active', revision: 0, bindings: {}, outbox: {} };
  state.conversation = {
    registryId: 'registry',
    servers: {
      [origin]: { creations: {}, sessions: { here: session, both: session } },
      [otherOrigin]: {
        creations: {},
        sessions: { there: session, both: session },
      },
    },
  };
  const observation = (sessionId, surface, source) => ({
    requestId: 'turn-' + sessionId,
    sessionId,
    mentionId: 'mention-' + sessionId,
    surface,
    context: 'local transcript excerpt',
    evidence: 'private evidence',
    source,
  });
  state.entities.push({
    id: 'person',
    type: 'PERSON',
    canonical: '다른이름',
    token: '[PERSON_001]',
    label: 'private label',
    status: 'confirmed',
    aliases: ['다른이름', '친구', '겹치는별칭'].map((surface) => ({
      surface,
      source: 'model_predicted',
    })),
    observations: [
      observation('there', '다른이름', 'user_confirmed'),
      observation('here', '친구', 'model_predicted'),
      observation('both', '겹치는별칭', 'model_predicted'),
    ],
  });
  assert.equal(await local.compareAndSwap(account, 0, state), true);
  assert.deepEqual(await readStoredPeople(local, origin, account), [
    {
      id: 'person',
      type: 'PERSON',
      name: '친구',
      token: '[PERSON_001]',
      status: 'provisional',
      aliases: [],
    },
  ]);
  assert.deepEqual(
    (await readStoredPeople(local, otherOrigin, account)).map(
      ({ name, aliases }) => [name, aliases],
    ),
    [['다른이름', []]],
  );
});
