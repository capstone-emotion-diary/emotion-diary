import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createServer } from 'node:http';
import test from 'node:test';
import { storage, pipeline } from './support/background.mjs';
import { testGeneralizer } from './support/generalization.mjs';
import { createLocalGeneralizer } from '../modules/local-identity/generalization.ts';
import {
  BackgroundConversation,
  conversationTransport,
} from '../modules/local-identity/conversation.ts';

function fakeServer() {
  const sessions = new Map();
  const wires = [];
  const creations = new Map();
  let replies = 0;
  let changed = false;
  const request = async (method, path, body) => {
    wires.push(structuredClone(body));
    if (path === '/v1/conversations') {
      if (!creations.has(body.request_id)) {
        const sid = randomUUID();
        creations.set(body.request_id, sid);
        sessions.set(sid, {
          revision: 0,
          turns: [],
          status: 'active',
          registry: body.registry_id,
        });
      }
      return {
        session_id: creations.get(body.request_id),
        revision: 0,
        status: 'active',
      };
    }
    const sid = path.split('/')[3];
    const session = sessions.get(sid);
    if (changed)
      throw new Error('conversation_memory_changed_start_new_session');
    if (path.endsWith('/close')) {
      session.status = 'closed';
      return {
        ...body,
        expected_revision: undefined,
        session_id: sid,
        status: 'closed',
        revision: body.expected_revision,
      };
    }
    if (path.endsWith('/turns')) {
      const old = session.turns.find(
        (t) => t.request_id === body.message.request_id,
      );
      if (old) return old.response;
      assert.equal(body.expected_revision, session.revision);
      const refs = body.memory_entity_refs;
      const response = {
        session_id: sid,
        request_id: body.message.request_id,
        revision: ++session.revision,
        masked_reply: '[PERSON_001]과 발표했군요.',
        action: 'respond',
        allowed_entity_refs: refs,
        response_source: 'model',
        memory: {
          status:
            body.use_memory && session.turns.length === 0 && sessions.size > 1
              ? 'provided'
              : 'empty',
          sources: [],
        },
      };
      session.turns.push({
        request_id: body.message.request_id,
        user: body.message,
        assistant: {
          masked_reply: response.masked_reply,
          action: response.action,
        },
        response,
      });
      replies++;
      return response;
    }
    return {
      session_id: sid,
      revision: session.revision,
      status: session.status,
      pending_generation: null,
      turns: session.turns.map(({ response, ...turn }) => turn),
    };
  };
  // JSON encoding removes undefined properties as real HTTP would.
  return {
    sessions,
    wires,
    request: async (...args) =>
      JSON.parse(JSON.stringify(await request(...args))),
    get replies() {
      return replies;
    },
    invalidate() {
      changed = true;
    },
  };
}
function setup(t, detectEntities, generalizer = testGeneralizer) {
  const dir = mkdtempSync(join(tmpdir(), 'chat-integration-'));
  const path = join(dir, 'phone.sqlite3');
  let opened = storage(path);
  const remote = fakeServer();
  const open = () => {
    const mask = pipeline(opened.storage, detectEntities);
    const chat = new BackgroundConversation(
      opened.storage,
      mask,
      'user-a',
      'https://conversation.example',
      randomUUID,
      (...args) => remote.request(...args),
      generalizer,
    );
    return { mask, chat };
  };
  t.after(() => {
    opened.db.close();
    rmSync(dir, { recursive: true, force: true });
  });
  return {
    ...open(),
    remote,
    storage: opened.storage,
    reopen() {
      opened.db.close();
      opened = storage(path);
      return open();
    },
    read: () => opened.storage.read('user-a'),
  };
}
const spans = [{ type: 'PERSON', surface: '합성민수', start: 0, end: 4 }];

test('generalize only the masked payload; persist output across retry and SQLite reopen', async (t) => {
  let calls = 0;
  const generalizer = createLocalGeneralizer({
    identity: 'native-contract-test-v1',
    async classify(text) {
      assert.ok(!text.includes('합성민수'));
      return { score: 0.9, truncated: false };
    },
    async clean(text) {
      calls++;
      return text.replace('민감한 세부 내용', '개인적인 일');
    },
  });
  const f = setup(t, async () => [], generalizer);
  const sid = await f.chat.create('create');
  await f.chat.prepare(
    sid,
    'protected',
    '합성민수와 민감한 세부 내용을 이야기했다.',
    spans,
  );
  const result = await f.chat.finalizeAndSend(sid, 'protected');
  assert.equal(result.restored_text, '합성민수과 발표했군요.');
  const wire = f.remote.wires.at(-1);
  assert.equal(
    wire.message.masked_text,
    '[PERSON_001]와 개인적인 일을 이야기했다.',
  );
  assert.ok(!JSON.stringify(wire).includes('민감한 세부 내용'));
  await f.reopen().chat.send(sid, 'protected');
  assert.equal(calls, 1);
  assert.notEqual(
    f.remote.sessions.get(sid).registry,
    (await f.read()).state.conversation.registryId,
  );
});

test('generalization failure produces no turn, memory amendment or diary edit HTTP request', async (t) => {
  const f = setup(t, undefined, {
    identity: 'missing-model-test',
    async protect() {
      throw new Error('generalization_model_missing');
    },
  });
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'blocked', '합성민수와 이야기했다.', spans);
  await f.mask.finalize('user-a', 'blocked', []);
  const count = f.remote.wires.length;
  await assert.rejects(
    f.chat.send(sid, 'blocked'),
    /generalization_model_missing/,
  );
  await assert.rejects(
    f.chat.amendMemory(sid, 'old-turn', 'blocked'),
    /generalization_model_missing/,
  );
  await assert.rejects(
    f.chat.diaryEdit(sid, 'draft', 0, 'blocked'),
    /generalization_model_missing/,
  );
  assert.equal(f.remote.wires.length, count);
});

test('generalized edits and memory amendments share the protected cache', async (t) => {
  let calls = 0;
  const f = setup(t, async () => [], {
    identity: 'edit-model-test',
    async protect(message) {
      calls++;
      return {
        ...message,
        masked_text: message.masked_text.replace('민감한 내용', '일부 내용'),
      };
    },
  });
  const sid = await f.chat.create('create');
  await f.chat.prepare(
    sid,
    'edited',
    '합성민수와 민감한 내용을 이야기했다.',
    spans,
  );
  await f.mask.finalize('user-a', 'edited', []);
  await f.chat.amendMemory(sid, 'old', 'edited');
  assert.equal(
    f.remote.wires.at(-1).message.masked_text,
    '[PERSON_001]와 일부 내용을 이야기했다.',
  );
  // Fake server intentionally has no diary implementation; validate the outbound request.
  await assert.rejects(f.chat.diaryEdit(sid, 'draft', 0, 'edited'));
  assert.equal(
    f.remote.wires.at(-1).message.masked_text,
    '[PERSON_001]와 일부 내용을 이야기했다.',
  );
  assert.equal(calls, 1);
});

test('changed generalization policy and pre-generalization sessions cannot reuse old histories', async (t) => {
  const generalizer = { ...testGeneralizer, identity: 'policy-a' };
  const f = setup(t, undefined, generalizer);
  const oldSid = await f.chat.create('old-create');
  generalizer.identity = 'policy-b';
  await assert.rejects(
    f.chat.prepare(oldSid, 'r', '합성민수', spans),
    /generalization_changed_start_new_session/,
  );
  const newSid = await f.chat.create('new-create');
  assert.notEqual(
    f.remote.sessions.get(oldSid).registry,
    f.remote.sessions.get(newSid).registry,
  );
});

for (const previousPolicy of ['versioned', 'unversioned']) {
  test(`previous ${previousPolicy} session keeps history, diary and memory deletion access`, async (t) => {
    const policy = { ...testGeneralizer, identity: 'old-policy' };
    const f = setup(t, undefined, policy);
    const sid = await f.chat.create('create');
    await f.chat.prepare(sid, 'sent', '합성민수와 걸었다.', spans);
    await f.chat.finalizeAndSend(sid, 'sent');
    if (previousPolicy === 'unversioned') {
      const { state, revision } = await f.read();
      delete state.conversation.servers['https://conversation.example']
        .sessions[sid].generalizationVersion;
      assert.ok(await f.storage.compareAndSwap('user-a', revision, state));
    }
    policy.identity = 'new-policy';
    const requests = [];
    const existing = f.remote.request;
    f.remote.request = async (method, path, body) => {
      requests.push({ method, path, body });
      if (path.endsWith('/diary-draft')) {
        return {
          draft_id: 'd',
          draft_revision: 1,
          source_revision: 1,
          status: 'draft',
          entry_id: null,
          masked_text: '[PERSON_001]와 걸었다.',
          allowed_entity_refs: [{ type: 'PERSON', token: '[PERSON_001]' }],
          source_request_ids: ['sent'],
          generation_mode: 'user_excerpt',
        };
      }
      if (path.includes('/memory')) return { deleted: true };
      return existing(method, path, body);
    };
    const before = (await f.read()).revision;
    assert.equal(
      (await f.chat.show(sid)).turns[0].restored_user,
      '합성민수와 걸었다.',
    );
    assert.equal(
      (await f.chat.diaryView(sid)).restored_text,
      '합성민수와 걸었다.',
    );
    await f.chat.amendMemory(sid, 'sent', 'remove-one', 0, true);
    await f.chat.excludeMemory(sid);
    assert.equal((await f.read()).revision, before);
    assert.deepEqual(
      requests.map(({ method, body }) => [method, body]),
      [
        ['GET', undefined],
        ['GET', undefined],
        [
          'POST',
          {
            request_id: 'remove-one',
            source_request_id: 'sent',
            expected_memory_revision: 0,
            delete: true,
          },
        ],
        ['DELETE', undefined],
      ],
    );
    for (const operation of [
      () => f.chat.send(sid, 'sent'),
      () => f.chat.diaryDraft(sid, 'regenerate'),
      () => f.chat.diaryConfirm(sid, 'd', 1, 'confirm', ['sent']),
      () => f.chat.amendMemory(sid, 'sent', 'rewrite'),
    ])
      await assert.rejects(
        operation(),
        /generalization_changed_start_new_session/,
      );
    assert.equal(requests.length, 4);
  });
}

test('session listing is read-only and concurrent storage revisions cannot rerun the Cleaner', async (t) => {
  let calls = 0;
  const f = setup(t, undefined, {
    identity: 'concurrent-protection',
    async protect(message) {
      calls++;
      const before = (await f.read()).revision;
      await f.chat.sessions();
      assert.equal((await f.read()).revision, before);
      return message;
    },
  });
  assert.deepEqual(await f.chat.sessions(), []);
  assert.equal((await f.read()).revision, 0);
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 걸었다.', spans);
  await f.mask.finalize('user-a', 'turn');
  const swap = f.storage.compareAndSwap;
  let conflicts = 0;
  f.storage.compareAndSwap = async (...args) => {
    if (calls && conflicts < 3) {
      conflicts++;
      return false;
    }
    return swap(...args);
  };
  await f.chat.send(sid, 'turn');
  assert.equal(conflicts, 3);
  assert.equal(calls, 1);
  assert.equal(f.remote.replies, 1);
});

test('overlapping protection for the same finalized input shares one pending model call', async (t) => {
  let calls = 0;
  const entered = Promise.withResolvers();
  const resume = Promise.withResolvers();
  const f = setup(t, undefined, {
    identity: 'single-flight-protection',
    async protect(message) {
      calls++;
      entered.resolve();
      await resume.promise;
      return message;
    },
  });
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 걸었다.', spans);
  await f.mask.finalize('user-a', 'turn');
  const turn = f.chat.send(sid, 'turn');
  await entered.promise;
  const amendment = f.chat.amendMemory(sid, 'previous', 'turn');
  await new Promise((resolve) => setImmediate(resolve));
  resume.resolve();
  await Promise.all([turn, amendment]);
  assert.equal(calls, 1);
  assert.equal(f.remote.replies, 1);
});

test('a finalized source changed while the Cleaner runs cannot create a pending turn', async (t) => {
  const f = setup(t, undefined, {
    identity: 'changed-source',
    async protect(message) {
      const { state, revision } = await f.read();
      state.requests[0].finalized.payload.masked_text += '바뀜';
      assert.ok(await f.storage.compareAndSwap('user-a', revision, state));
      return message;
    },
  });
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 걸었다.', spans);
  await f.mask.finalize('user-a', 'turn');
  await assert.rejects(f.chat.send(sid, 'turn'), /request_id_conflict/);
  assert.deepEqual((await f.chat.sessions())[0].pending_request_ids, []);
  assert.equal(f.remote.replies, 0);
});

test('an alias registered during the post-Cleaner check blocks the CAS retry without running the Cleaner twice', async (t) => {
  let calls = 0;
  const f = setup(
    t,
    async () => {
      await f.mask.register('user-a', 'ORGANIZATION', '다온연구기관', '', [
        '다온회',
      ]);
      return [];
    },
    {
      identity: 'concurrent-alias',
      async protect(message) {
        calls++;
        return { ...message, masked_text: message.masked_text + ' 다온회' };
      },
    },
  );
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 걸었다.', spans);
  const before = f.remote.wires.length;
  await assert.rejects(
    f.chat.finalizeAndSend(sid, 'turn'),
    /generalization_unmasked_entity/,
  );
  assert.equal(calls, 1);
  assert.equal(f.remote.wires.length, before);
  assert.deepEqual((await f.chat.sessions())[0].pending_request_ids, []);
});

test('a saved outbox retry rechecks aliases registered after the first attempt', async (t) => {
  let calls = 0;
  const f = setup(t, async () => [], {
    identity: 'pending-alias',
    async protect(message) {
      calls++;
      return { ...message, masked_text: message.masked_text + ' 다온회' };
    },
  });
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 걸었다.', spans);
  const normal = f.remote.request;
  f.remote.request = () => {
    throw new Error('connection_lost');
  };
  await assert.rejects(f.chat.finalizeAndSend(sid, 'turn'), /connection_lost/);
  assert.deepEqual((await f.chat.sessions())[0].pending_request_ids, ['turn']);
  f.remote.request = normal;
  await f.mask.register('user-a', 'ORGANIZATION', '다온연구기관', '', [
    '다온회',
  ]);
  const before = f.remote.wires.length;
  const { chat } = f.reopen();
  await assert.rejects(
    chat.send(sid, 'turn'),
    /generalization_unmasked_entity/,
  );
  assert.equal(calls, 1);
  assert.equal(f.remote.wires.length, before);
});

test('raw Android turn detects names and organizations, masks contacts and sends only tokens', async (t) => {
  let calls = 0;
  const f = setup(t, async (view) => {
    calls++;
    assert.ok(!view.includes('02.1234.5678'));
    return [
      { type: 'PERSON', surface: '김민아', start: 1, end: 4 },
      { type: 'ORGANIZATION', surface: '단풍공방', start: 6, end: 10 },
    ];
  });
  const sid = await f.chat.create('create');
  const text = '🎵김민아가 단풍공방에 02.1234.5678로 전화했다.';
  await f.chat.prepare(sid, 'raw', text);
  await f.chat.prepare(sid, 'raw', text, []);
  assert.equal(calls, 1);
  await f.chat.finalizeAndSend(sid, 'raw');
  assert.equal(
    f.remote.wires.at(-1).message.masked_text,
    '🎵[PERSON_001]가 [ORG_001]에 [PHONE_001]로 전화했다.',
  );
  assert.equal(await f.mask.roundtrip('user-a', 'raw'), text);
  await assert.rejects(
    f.mask.restore('user-a', '전화 02.1234.5678', []),
    /generated_unmasked_contact/,
  );
  const saved = await f.read();
  const payload = saved.state.requests[0].finalized.payload;
  payload.masked_text += ' 02.1234.5678';
  await f.storage.compareAndSwap('user-a', saved.revision, saved.state);
  const sent = f.remote.wires.length;
  for (const run of [
    () => f.mask.finalize('user-a', 'raw'),
    () => f.chat.send(sid, 'raw'),
    () => f.chat.amendMemory(sid, 'previous', 'raw'),
    () => f.chat.diaryEdit(sid, 'draft', 1, 'raw'),
  ])
    await assert.rejects(run(), /unmasked_contact/);
  assert.equal(f.remote.wires.length, sent);
});

test('an unavailable or invalid detector cannot create a sendable turn even with an empty span list', async (t) => {
  let broken = true;
  const f = setup(t, async () => {
    if (broken) throw new Error('ner_model_missing');
    return [{ type: 'PERSON', start: 0, end: 1, surface: '기' }];
  });
  const sid = await f.chat.create('create');
  const wires = f.remote.wires.length;
  await assert.rejects(
    f.chat.prepare(sid, 'raw', '김민아를 만났다', []),
    /ner_model_missing/,
  );
  broken = false;
  await assert.rejects(
    f.chat.prepare(sid, 'raw', '김민아를 만났다'),
    /invalid_pipeline_span/,
  );
  assert.equal((await f.read()).state.requests.length, 0);
  await assert.rejects(f.chat.send(sid, 'raw'), /request_not_finalized/);
  assert.equal(f.remote.wires.length, wires);
});

test('old finalized records with a missed name are held before a pending turn, memory change or diary edit can send them', async (t) => {
  const f = setup(t, async () => [
    { type: 'PERSON', surface: '김민아', start: 0, end: 3 },
  ]);
  const sid = await f.chat.create('create');
  const text = '김민아는 단풍공방에 갔다.';
  await f.chat.prepare(sid, 'legacy', text, [
    { type: 'ORGANIZATION', surface: '단풍공방', start: 5, end: 9 },
  ]);
  await f.mask.finalize('user-a', 'legacy');
  const saved = await f.read();
  delete saved.state.requests[0].prepared.spanSource;
  await f.storage.compareAndSwap('user-a', saved.revision, saved.state);
  const count = f.remote.wires.length;
  for (const call of [
    () => f.mask.finalize('user-a', 'legacy'),
    () => f.chat.send(sid, 'legacy'),
    () => f.chat.amendMemory(sid, 'old', 'legacy'),
    () => f.chat.diaryEdit(sid, 'draft', 1, 'legacy'),
  ])
    await assert.rejects(call(), /legacy_masking_requires_new_request/);
  assert.equal(f.remote.wires.length, count);
  assert.deepEqual(
    (await f.read()).state.conversation.servers['https://conversation.example']
      .sessions[sid].outbox,
    {},
  );
});

test('SQLite restart, registry stability, session recall, local history and token-only transport', async (t) => {
  const f = setup(t);
  let { chat } = f;
  const sid = await chat.create('create-a');
  await chat.prepare(sid, 'turn-a', '합성민수와 발표했다.', spans);
  const first = await chat.finalizeAndSend(sid, 'turn-a');
  assert.equal(first.restored_text, '합성민수과 발표했군요.');
  await chat.close(sid, 'close-a');
  const registry = (await f.read()).state.conversation.registryId;
  ({ chat } = f.reopen());
  assert.equal(await chat.create('create-a'), sid);
  const second = await chat.create('create-b');
  assert.equal((await f.read()).state.conversation.registryId, registry);
  await chat.prepare(second, 'turn-b', '합성민수와 발표했던 거 기억나?', spans);
  const result = await chat.finalizeAndSend(second, 'turn-b');
  assert.equal(result.memory.status, 'provided');
  assert.equal((await f.read()).state.entities.length, 1);
  assert.equal(
    (await chat.show(second)).turns[0].restored_user,
    '합성민수와 발표했던 거 기억나?',
  );
  assert.equal(
    (await chat.send(second, 'turn-b')).restored_text,
    result.restored_text,
  );
  assert.equal(f.remote.replies, 2);
  assert.ok(!JSON.stringify(f.remote.wires).includes('합성민수'));
  f.remote.invalidate();
  await assert.rejects(
    chat.send(second, 'turn-b'),
    /conversation_memory_changed/,
  );
});

test('lost response persists identical outbox for retry and blocks another turn or close', async (t) => {
  const f = setup(t);
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn-a', '합성민수와 발표했다.', spans);
  await f.mask.finalize('user-a', 'turn-a');
  const normal = f.remote.request;
  let drop = true;
  f.remote.request = async (...args) => {
    const response = await normal(...args);
    if (args[1].endsWith('/turns') && drop) {
      drop = false;
      throw new Error('connection_lost');
    }
    return response;
  };
  await assert.rejects(f.chat.send(sid, 'turn-a'), /connection_lost/);
  await f.chat.prepare(sid, 'turn-b', '합성민수와 발표했다.', spans);
  await f.mask.finalize('user-a', 'turn-b');
  await assert.rejects(f.chat.send(sid, 'turn-b'), /local_turn_pending/);
  await assert.rejects(f.chat.close(sid, 'close'), /local_turn_pending/);
  const { chat } = f.reopen();
  await assert.rejects(chat.send(sid, 'turn-a', false), /request_id_conflict/);
  assert.ok(
    (await chat.send(sid, 'turn-a')).restored_text.includes('합성민수'),
  );
  assert.equal(f.remote.replies, 1);
  const sent = f.remote.wires.filter(
    (b) => b?.message?.request_id === 'turn-a',
  );
  assert.deepEqual(sent[0], sent[1]);
});

test('unknown reply tokens and foreign local sessions fail before committing', async (t) => {
  const f = setup(t);
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 발표했다.', spans);
  const normal = f.remote.request;
  f.remote.request = async (...args) => {
    const r = await normal(...args);
    return args[1].endsWith('/turns')
      ? { ...r, masked_reply: '[PERSON_999]이 왔어.' }
      : r;
  };
  await assert.rejects(
    f.chat.finalizeAndSend(sid, 'turn'),
    /generated_token_not_allowed/,
  );
  assert.equal(
    (await f.read()).state.conversation.servers['https://conversation.example']
      .sessions[sid].revision,
    0,
  );
  await assert.rejects(
    f.chat.show('foreign-session'),
    /unknown_local_conversation/,
  );
  await assert.rejects(f.chat.create('__proto__'), /invalid_id/);
});

test('HTTP transport sends auth, refuses remote cleartext and redirects', async (t) => {
  assert.throws(
    () =>
      conversationTransport('http://remote.example', 'synthetic-test-token'),
    /invalid_conversation_server/,
  );
  const received = [];
  const server = createServer(async (req, res) => {
    received.push(req.headers.authorization);
    if (req.url === '/redirect') {
      res.writeHead(302, { Location: '/target' });
      res.end();
    } else {
      res.setHeader('Content-Type', 'application/json');
      res.end('{"ok":true}');
    }
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const transport = conversationTransport(
    `http://127.0.0.1:${server.address().port}`,
    'synthetic-test-token',
  );
  assert.deepEqual(await transport('GET', '/ok'), { ok: true });
  await assert.rejects(transport('GET', '/redirect'));
  assert.deepEqual(received, [
    'Bearer synthetic-test-token',
    'Bearer synthetic-test-token',
  ]);
});

test('generation-cost consent is explicit per call and never persisted in the outbox', async (t) => {
  const f = setup(t);
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 발표했다.', spans);
  await f.mask.finalize('user-a', 'turn');
  const normal = f.remote.request;
  const attempts = [];
  f.remote.request = async (method, path, body) => {
    if (path.endsWith('/turns')) {
      attempts.push(body.regenerate_after_attempt);
      if (body.regenerate_after_attempt !== 2)
        throw new Error('bedrock_outcome_unknown');
    }
    return normal(method, path, body);
  };
  await assert.rejects(f.chat.send(sid, 'turn'), /bedrock_outcome_unknown/);
  assert.deepEqual((await f.chat.sessions())[0].pending_request_ids, ['turn']);
  await assert.rejects(f.chat.send(sid, 'turn'), /bedrock_outcome_unknown/);
  await f.chat.send(sid, 'turn', true, 2);
  assert.deepEqual(attempts, [undefined, undefined, 2]);
  const state = (await f.read()).state.conversation.servers[
    'https://conversation.example'
  ];
  assert.ok(
    !('regenerate_after_attempt' in state.sessions[sid].outbox.turn.body),
  );
  await f.chat.send(sid, 'turn');
  assert.equal(f.remote.replies, 1);
});

test('generalized text cannot expose a masked surface, registered alias or new NER entity at any send boundary', async (t) => {
  for (const [extra, kind] of [
    ['합성민수', 'source'],
    ['푸른연구회', 'alias'],
    ['가상공방', 'detected'],
    ['새 인물', 'missing-detector'],
  ]) {
    await t.test(kind, async (sub) => {
      const classifier =
        kind === 'missing-detector'
          ? undefined
          : async (view) => {
              assert.ok(!view.includes('[PERSON_'));
              return kind === 'detected'
                ? [
                    {
                      type: 'ORGANIZATION',
                      surface: extra,
                      start: view.indexOf(extra),
                      end: view.indexOf(extra) + extra.length,
                    },
                  ]
                : [];
            };
      const f = setup(sub, classifier, {
        identity: 'unsafe-test',
        async protect(message) {
          return { ...message, masked_text: message.masked_text + ' ' + extra };
        },
      });
      await f.mask.register('user-a', 'ORGANIZATION', '푸른연구기관', '', [
        '푸른연구회',
      ]);
      const sid = await f.chat.create('create');
      await f.chat.prepare(sid, 'turn', '합성민수와 산책했다.', spans);
      await f.mask.finalize('user-a', 'turn');
      const count = f.remote.wires.length;
      const error =
        kind === 'missing-detector'
          ? /entity_detector_unavailable/
          : /generalization_unmasked_entity/;
      for (const action of [
        () => f.chat.send(sid, 'turn'),
        () => f.chat.amendMemory(sid, 'previous', 'turn'),
        () => f.chat.diaryEdit(sid, 'draft', 0, 'turn'),
      ])
        await assert.rejects(action, error);
      assert.equal(f.remote.wires.length, count);
    });
  }
});

test('pre-fix cached Cleaner output is rechecked before a retry', async (t) => {
  const f = setup(t, async () => [], testGeneralizer);
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 걸었다.', spans);
  await f.mask.finalize('user-a', 'turn');
  await f.chat.amendMemory(sid, 'previous', 'turn');
  const saved = await f.read();
  const prior =
    saved.state.conversation.servers['https://conversation.example']
      .generalizationCache.turn;
  prior.message.masked_text += ' 합성민수';
  await f.storage.compareAndSwap('user-a', saved.revision, saved.state);
  const count = f.remote.wires.length;
  await assert.rejects(
    f.reopen().chat.send(sid, 'turn'),
    /generalization_unmasked_entity/,
  );
  assert.equal(f.remote.wires.length, count);
});

test('Cleaner expansion uses server code-point limit before enqueue and lets the next turn proceed', async (t) => {
  const f = setup(t, async () => [], {
    identity: 'expanding-test',
    async protect(message) {
      const token = '[PERSON_001]';
      return {
        ...message,
        masked_text:
          token +
          '🏝'.repeat(
            (message.request_id === 'large' ? 2001 : 2000) - token.length,
          ),
      };
    },
  });
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'large', '합성민수와 이야기했다.', spans);
  const before = f.remote.wires.length;
  await assert.rejects(
    f.chat.finalizeAndSend(sid, 'large'),
    /conversation_message_too_long/,
  );
  await assert.rejects(
    f.chat.amendMemory(sid, 'old', 'large'),
    /conversation_message_too_long/,
  );
  assert.equal(f.remote.wires.length, before);
  assert.deepEqual((await f.chat.sessions())[0].pending_request_ids, []);
  await f.chat.prepare(sid, 'boundary', '합성민수와 이야기했다.', spans);
  await f.chat.finalizeAndSend(sid, 'boundary');
  assert.equal(
    Array.from(f.remote.wires.at(-1).message.masked_text).length,
    2000,
  );
  await f.chat.close(sid, 'close');
});

test('an explicit server length rejection releases a pending request; generic 413 stays pending', async (t) => {
  const f = setup(t);
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 산책했다.', spans);
  const normal = f.remote.request;
  let failure = { error: 'context_limit_reached' };
  const server = createServer((_req, res) => {
    res.writeHead(413, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify(failure));
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const transport = conversationTransport(
    `http://127.0.0.1:${server.address().port}`,
    'synthetic-test-token',
  );
  f.remote.request = (method, path, body) =>
    path.endsWith('/turns')
      ? transport(method, path, body)
      : normal(method, path, body);
  await assert.rejects(f.chat.finalizeAndSend(sid, 'turn'), /http_status_413/);
  assert.deepEqual((await f.chat.sessions())[0].pending_request_ids, ['turn']);
  failure = {
    error: 'conversation_message_too_long',
    stage: 'request_validation',
  };
  const { chat } = f.reopen();
  await assert.rejects(chat.send(sid, 'turn'), /conversation_message_too_long/);
  assert.deepEqual((await chat.sessions())[0].pending_request_ids, []);
  f.remote.request = normal;
  await chat.prepare(sid, 'edited', '합성민수와 만났다.', spans);
  await chat.finalizeAndSend(sid, 'edited');
  await chat.close(sid, 'close');
});

test('conversation style is sent only when chosen and kept per local session', async (t) => {
  const f = setup(t);
  const creates = () =>
    f.remote.wires.filter((body) => body && 'registry_id' in body);

  const plain = await f.chat.create('create-plain');
  assert.equal('style' in creates()[0], false);

  const listening = await f.chat.create('create-listening', 'listening');
  assert.equal(creates()[1].style, 'listening');
  assert.equal(await f.chat.create('create-listening', 'listening'), listening);
  assert.equal(creates().length, 2);

  const styles = Object.fromEntries(
    (await f.chat.sessions()).map((s) => [s.session_id, s.style]),
  );
  assert.deepEqual(styles, { [plain]: 'guided', [listening]: 'listening' });

  // 서버와 같이, 같은 생성 ID에 다른 방식은 보내기 전에 막는다.
  await assert.rejects(
    f.chat.create('create-listening'),
    /request_id_conflict/,
  );
  await assert.rejects(
    f.chat.create('create-plain', 'comforting'),
    /request_id_conflict/,
  );
  assert.equal(await f.chat.create('create-plain', 'guided'), plain);
  await assert.rejects(
    f.chat.create('create-bad', 'quick'),
    /invalid_conversation_style/,
  );
  assert.equal(creates().length, 2);
});
