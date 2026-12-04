import test from 'node:test';
import assert from 'node:assert/strict';
import { emptyMemory } from '../modules/local-identity/pipeline-types.ts';
import {
  exportNames,
  importNames,
  recoveredDiary,
} from '../modules/local-identity/recovery.ts';
import { storage } from './support/background.mjs';

test('a new device restores only verified diary display names and never imports pending turns', async () => {
  const owner = {
    account: 'account_' + '1'.repeat(32),
    authority: 'https://auth.test',
    server: 'https://ai.test',
  };
  const state = emptyMemory();
  state.entities = [{ token: '[PERSON_001]', id: 'e1' }];
  state.requests = [{ prepared: { text: 'private unsent draft' } }];
  state.conversation = {
    registryId: 'original',
    servers: {
      [owner.server]: {
        creations: { private: 'request' },
        sessions: {
          chat: {
            revision: 2,
            bindings: {
              '[PERSON_001]': { entityId: 'e1', canonical: '김가람' },
            },
            status: 'active',
            outbox: {
              committed: {
                body: { message: { masked_text: '[PERSON_001]과 산책' } },
                response: { masked_reply: '네.' },
              },
              pending: { body: { secret: 'do-not-transfer' } },
            },
          },
        },
      },
    },
  };
  const backup = exportNames(state, owner);
  assert.ok(
    !backup.includes('unsent') &&
      !backup.includes('outbox') &&
      !backup.includes('do-not-transfer') &&
      !backup.includes('creations'),
  );
  const fresh = storage(':memory:').storage;
  await assert.rejects(
    importNames(fresh, { ...owner, account: 'different' }, backup),
    /invalid_backup/,
  );
  await assert.rejects(
    importNames(fresh, { ...owner, server: 'https://other.test' }, backup),
    /invalid_backup/,
  );
  await importNames(fresh, owner, backup);
  await importNames(fresh, owner, backup);
  const newDevice = (await fresh.read(owner.account)).state;
  assert.equal(newDevice.conversation, undefined);
  assert.deepEqual(newDevice.requests, []);
  assert.deepEqual(newDevice.counters, {});
  assert.deepEqual(newDevice.entities, []);
  assert.equal(newDevice.recoveredNames.length, 1);
  const row = {
    session_id: 'chat',
    registry_id: 'original',
    masked_text: '📒[PERSON_001]로부터 [PERSON_001]와 산책한 소식을 들었다.',
    masked_title: '[PERSON_001]는요',
    allowed_entity_refs: [{ type: 'PERSON', token: '[PERSON_001]' }],
  };
  const displayed = recoveredDiary(newDevice.recoveredNames, owner, row);
  assert.equal(
    displayed.body,
    '📒김가람으로부터 김가람과 산책한 소식을 들었다.',
  );
  assert.equal(displayed.title, '김가람은요');
  assert.deepEqual(
    displayed.restored.map(({ start, end }) =>
      displayed.body.slice(start, end),
    ),
    ['김가람', '김가람'],
  );
  for (const changed of [{ registry_id: 'new' }, { session_id: 'other' }])
    assert.equal(
      recoveredDiary(newDevice.recoveredNames, owner, { ...row, ...changed }),
      undefined,
    );
  const partial = recoveredDiary(newDevice.recoveredNames, owner, {
    ...row,
    allowed_entity_refs: [],
  });
  assert.equal(partial.body, row.masked_text);
  assert.equal(partial.complete, false);
  await assert.rejects(
    importNames(fresh, owner, backup.replace('김가람', '다른 이름')),
    /backup_binding_conflict/,
  );
});

test('원문 대화에 없던 일기 편집·보관함 제목의 이름까지 같은 세션에서 복원한다', async () => {
  const owner = {
    account: 'user-a',
    authority: 'https://account.test',
    server: 'https://ai.test',
  };
  const draftName = { entityId: 'a', canonical: '가람' };
  const titleName = { entityId: 'b', canonical: '나래' };
  const state = emptyMemory();
  state.entities = [
    { id: 'a', token: '[PERSON_001]' },
    { id: 'b', token: '[PERSON_002]' },
  ];
  const session = {
    bindings: {},
    outbox: {},
    diaries: { draft: { '[PERSON_001]': draftName } },
    confirmedDiary: {
      entryId: 'entry',
      sourceRevision: 1,
      bindings: { '[PERSON_001]': draftName },
      displayBindings: { '[PERSON_001]': draftName, '[PERSON_002]': titleName },
    },
  };
  state.conversation = {
    registryId: 'registry',
    servers: { [owner.server]: { sessions: { chat: session } } },
  };
  const fresh = storage(':memory:').storage;
  await importNames(fresh, owner, exportNames(state, owner));
  const names = (await fresh.read(owner.account)).state.recoveredNames;
  const row = {
    session_id: 'chat',
    registry_id: 'registry',
    masked_title: '[PERSON_002]의 하루',
    masked_text: '[PERSON_001]',
    allowed_entity_refs: [
      { type: 'PERSON', token: '[PERSON_001]' },
      { type: 'PERSON', token: '[PERSON_002]' },
    ],
  };
  const restored = recoveredDiary(names, owner, row);
  assert.equal(restored.complete, true);
  assert.equal(restored.body, '가람');
  assert.equal(restored.title, '나래의 하루');
  session.confirmedDiary.bindings['[PERSON_001]'] = {
    ...draftName,
    canonical: '다른이름',
  };
  assert.throws(() => exportNames(state, owner), /backup_binding_conflict/);
});
