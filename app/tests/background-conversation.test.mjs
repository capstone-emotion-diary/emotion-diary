import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createServer } from 'node:http';
import test from 'node:test';
import { storage, pipeline } from './support/background.mjs';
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
function setup(t, detectEntities) {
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

test('diary render corrects person/org particles only, across draft, view and confirmation', async (t) => {
  const f = setup(t, async () => []);
  await f.mask.register('user-a', 'PERSON', '민수');
  await f.mask.register('user-a', 'ORGANIZATION', '서울대병원');
  await f.mask.register('user-a', 'PHONE', '010-0000-0002');
  await f.mask.register('user-a', 'EMAIL', 'sample@example.com');
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '오늘은 기록을 정리했다.', []);
  const reply = await f.chat.finalizeAndSend(sid, 'turn');
  assert.equal(reply.restored_text, '민수과 발표했군요.'); // Chat replies are unchanged.
  const masked =
    '[PERSON_001]과 [ORG_001]는 조용했다. [PHONE_001]은 [EMAIL_001]으로 적었다.';
  const expected =
    '민수와 서울대병원은 조용했다. 010-0000-0002은 sample@example.com으로 적었다.';
  const refs = [
    { type: 'EMAIL', token: '[EMAIL_001]' },
    { type: 'ORGANIZATION', token: '[ORG_001]' },
    { type: 'PERSON', token: '[PERSON_001]' },
    { type: 'PHONE', token: '[PHONE_001]' },
  ];
  const normal = f.remote.request;
  f.remote.request = async (method, path, body) => {
    if (path.includes('/diary-draft'))
      return {
        draft_id: 'draft',
        draft_revision: 1,
        source_revision: 1,
        status: path.endsWith('/confirm') ? 'confirmed' : 'draft',
        entry_id: path.endsWith('/confirm') ? 'entry' : null,
        masked_text: masked,
        allowed_entity_refs: refs,
        source_request_ids: ['turn'],
        generation_mode: 'user_excerpt',
      };
    return normal(method, path, body);
  };
  const draft = await f.chat.diaryDraft(sid, 'draft');
  const { chat } = f.reopen();
  for (const result of [
    draft,
    await chat.diaryView(sid),
    await chat.diaryConfirm(sid, 'draft', 1, 'confirm', ['turn']),
  ]) {
    assert.equal(result.restored_text, expected);
    assert.equal(result.masked_text, masked);
    assert.deepEqual(result.allowed_entity_refs, refs);
  }
  assert.equal((await chat.diaryView(sid)).restored_text, expected);
  f.remote.request = async () => ({
    draft_id: 'draft',
    draft_revision: 1,
    source_revision: 1,
    status: 'draft',
    entry_id: null,
    masked_text: '[PERSON_999]과 갔다.',
    allowed_entity_refs: [{ type: 'PERSON', token: '[PERSON_999]' }],
    source_request_ids: ['turn'],
    generation_mode: 'user_excerpt',
  });
  await assert.rejects(chat.diaryView(sid), /generated_token_not_allowed/);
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
