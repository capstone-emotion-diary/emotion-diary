import assert from 'node:assert/strict';
import { createHash, randomUUID } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';

import { BackgroundPipeline } from '../modules/local-identity/pipeline.ts';
import { nativeStorage } from '../modules/local-identity/background.ts';
import { validateDecisions } from '../modules/local-identity/validation.ts';

// Exercise the native storage contract against real SQLite, including reopen/CAS.
function database(path = ':memory:') {
  const db = new DatabaseSync(path);
  db.exec(
    'CREATE TABLE IF NOT EXISTS memory(scope TEXT PRIMARY KEY, revision INTEGER, state TEXT); CREATE TABLE IF NOT EXISTS vectors(scope TEXT, key TEXT, vector TEXT, PRIMARY KEY(scope,key));',
  );
  return {
    db,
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
    async cacheVector(scope, key, vector) {
      db.prepare('INSERT OR REPLACE INTO vectors VALUES (?,?,?)').run(
        scope,
        key,
        vector,
      );
    },
  };
}
const hash = async (value) => createHash('sha256').update(value).digest('hex');

test('restores legacy evidence and retrieves an old observation after 100 newer mentions', async (t) => {
  let peer;
  const { engine, storage } = setup(t, (m) => ({
    action: 'link_existing',
    target: peer.id,
    evidence: m.surface,
  }));
  peer = await engine.register('alice', 'PERSON', '민수');
  const other = await engine.register('alice', 'PERSON', '민수');
  const clue =
    '😀 민수가 “졸업작품이야. 내가 만들었어”라고 말했다. 다만 실험실 발표는 다른 동창과 했다.';
  for (const [id, text] of [
    ['old', clue],
    ['work', '민수와 회식을 했다.'],
  ]) {
    await engine.prepare('alice', id, 'then', text, [span(text, '민수')]);
    await engine.finalize('alice', id);
  }
  const { state, revision } = await storage.read('alice');
  delete state.observationContextVersion;
  const observations = state.entities.find(
    (e) => e.id === peer.id,
  ).observations;
  observations[0].context = '민수와 졸';
  for (let i = 1; i < 100; i++) {
    const requestId = 'work-' + i;
    const prepared = state.requests[1].prepared;
    state.requests.push({ prepared: { ...prepared, requestId } });
    observations.push({ ...observations[1], requestId });
  }
  assert.ok(await storage.compareAndSwap('alice', revision, state));
  const text = '졸업작품을 같이 만든 민수였어.';
  const p = await engine.prepare('alice', 'again', 'today', text, [
    span(text, '민수'),
  ]);
  const candidates = p.bundle.mentions[0].candidates;
  assert.equal(
    candidates.find((c) => c.entity_id === peer.id).contexts[0],
    clue,
  );
  assert.deepEqual(
    candidates.find((c) => c.entity_id === other.id).contexts,
    [],
  );
  assert.equal(candidates.length, 2);
});
function runtime(
  choose = (m) => ({ action: 'create_new', target: '', evidence: m.surface }),
) {
  return {
    modelIdentity: 'scripted-boundary-test-not-model-quality',
    encoderIdentity: 'deterministic-boundary-test-not-real-e5',
    hash,
    uuid: randomUUID,
    async embed() {
      return [1, 0.1];
    },
    async decide(bundle) {
      const decisions = bundle.mentions.map((m, i) => ({
        mention_id: m.mention_id,
        ...choose(m, i, bundle),
      }));
      return validateDecisions({ decisions }, bundle);
    },
  };
}
const span = (text, surface, from = 0, type = 'PERSON') => {
  const start = Array.from(text.slice(0, text.indexOf(surface, from))).length;
  return { type, surface, start, end: start + Array.from(surface).length };
};
function setup(t, judge, topK = 5) {
  const native = database();
  t.after(() => native.db.close());
  const storage = nativeStorage(native);
  return {
    native,
    storage,
    engine: new BackgroundPipeline(storage, runtime(judge), topK),
  };
}

test('explicit relationship facts update candidate passages after finalization and supersede stale snippets', async (t) => {
  let yerin;
  const { engine, storage } = setup(t, (m) => ({
    action: 'link_existing',
    target: yerin.id,
    evidence: m.surface,
  }));
  yerin = await engine.register(
    'owner',
    'PERSON',
    '한예린',
    '대학 친구 · 수영 코치',
  );
  const save = async (id, text, name = '한예린') => {
    await engine.prepare('owner', id, 'first', text, [span(text, name)]);
    return engine.finalize('owner', id);
  };
  const project = async (id, session = 'next') => {
    const text = '한예린에게 연락했다.';
    const prepared = await engine.prepare('owner', id, session, text, [
      span(text, '한예린'),
    ]);
    return prepared.bundle.mentions[0].candidates[0];
  };
  await save('old', '대학 친구 한예린과 점심을 먹었어.');
  await save('other', '한예린과 도서관에 갔다.');
  await save('addition', '예린이는 내 고등학교 친구이기도 해.', '예린');
  assert.match((await project('before')).label, /대학 친구/);
  assert.match((await project('before')).label, /고등학교 친구/);
  const text = '예린이는 대학 친구가 아니라 고등학교 친구야.';
  await engine.prepare('owner', 'fix', 'first', text, [span(text, '예린')]);
  assert.match(
    (await storage.read('owner')).state.entities[0].label,
    /대학 친구/,
  );
  const payload = await engine.finalize('owner', 'fix');
  assert.deepEqual(await engine.finalize('owner', 'fix'), payload);
  assert.equal(Object.hasOwn(payload, 'relationFacts'), false);
  const after = await project('after');
  assert.equal(after.label, '고등학교 친구 · 수영 코치');
  assert.equal(
    after.contexts.some((s) => s.includes('대학 친구')),
    false,
  );
  assert.ok(after.contexts.includes('한예린과 도서관에 갔다.'));
  const local = (await storage.read('owner')).state.entities[0];
  assert.equal(local.registeredLabel, '대학 친구 · 수영 코치');
  assert.equal(
    local.relationFacts.find((f) => f.role === '대학 친구').requestId,
    'fix',
  );
  assert.equal(
    local.observations.filter((o) => o.requestId === 'fix').length,
    1,
  );
  assert.ok(
    local.observations.find((o) => o.requestId === 'old')
      .supersededForRetrieval,
  );
  await save('again', '한예린은 내 대학 친구이기도 해.');
  const again = await project('reactivated');
  assert.match(again.label, /대학 친구/);
  assert.equal(
    again.contexts.some((s) => s === text),
    false,
  );
  assert.ok(again.contexts.includes('한예린은 내 대학 친구이기도 해.'));
});

test('new named person learns an explicit role, but a model choice between two given-name matches cannot edit either profile', async (t) => {
  let selected;
  const { engine, storage } = setup(t, (m) =>
    selected
      ? { action: 'link_existing', target: selected, evidence: m.surface }
      : { action: 'create_new', target: '', evidence: m.surface },
  );
  const first = '대학 친구 한예린과 점심을 먹었어.';
  await engine.prepare('owner', 'new', 's', first, [span(first, '한예린')]);
  await engine.finalize('owner', 'new');
  const newlyCreated = (await storage.read('owner')).state.entities[0];
  assert.equal(newlyCreated.label, '대학 친구');
  assert.equal(newlyCreated.status, 'provisional');
  selected = newlyCreated.id;
  await engine.register('owner', 'PERSON', '박예린', '대학 친구');
  const correction = '예린이는 대학 친구가 아니라 고등학교 친구야.';
  await engine.prepare('owner', 'ambiguous', 's', correction, [
    span(correction, '예린'),
  ]);
  await engine.finalize('owner', 'ambiguous');
  const unreviewed = (await storage.read('owner')).state.entities;
  assert.deepEqual(
    unreviewed.map((e) => e.label),
    ['대학 친구', '대학 친구'],
  );
  assert.ok(
    unreviewed[0].observations.find((o) => o.requestId === 'ambiguous')
      .supersededForRetrieval,
  );
  await engine.prepare('owner', 'reviewed', 's', correction, [
    span(correction, '예린'),
  ]);
  await engine.finalize('owner', 'reviewed', [
    { mentionId: 'm1', action: 'existing', entityId: selected },
  ]);
  assert.deepEqual(
    (await storage.read('owner')).state.entities.map((e) => e.label),
    ['고등학교 친구', '대학 친구'],
  );
});

test('auto NER repairs confirmed aliases and holds matching homonyms plus dependent pronouns', async (t) => {
  const db = database();
  t.after(() => db.db.close());
  const mock = runtime((m, index) => ({
    action: index === 0 ? 'link_existing' : 'link_mention',
    target: index === 0 ? m.candidates[0].entity_id : 'm1',
    evidence: m.surface,
  }));
  let partial = false;
  mock.detectEntities = async () =>
    partial ? [{ type: 'PERSON', surface: '민', start: 2, end: 3 }] : [];
  const engine = new BackgroundPipeline(nativeStorage(db), mock);
  await engine.register('a', 'PERSON', '김민아', '', ['민아']);
  await engine.register('a', 'PERSON', '박민아', '', ['민아']);
  const text = '😀 민아를 만났다. 걔가 왔다.';
  const prepared = await engine.prepare('a', 'r', 'day', text);
  assert.deepEqual(
    prepared.spans.map((s) => s.surface),
    ['민아', '걔'],
  );
  assert.deepEqual(
    prepared.plans.map((p) => p.action),
    ['unresolved', 'unresolved'],
  );
  await assert.rejects(engine.finalize('a', 'r'), /confirmation_required/);
  partial = true;
  await assert.rejects(
    engine.prepare('a', 'retry', 'day', text),
    /alias_overlap_requires_review/,
  );
});

test('one detected organization collision keeps review candidates and contacts without running the judge', async (t) => {
  const db = database();
  t.after(() => db.db.close());
  let calls = 0;
  const mock = runtime((m) => {
    calls++;
    return {
      action: 'link_existing',
      target: m.candidates[0].entity_id,
      evidence: m.surface,
    };
  });
  const name = 'studio a';
  mock.detectEntities = async (text) => [span(text, name, 0, 'ORGANIZATION')];
  const engine = new BackgroundPipeline(nativeStorage(db), mock);
  const first = await engine.register('a', 'ORGANIZATION', 'Studio A');
  const second = await engine.register(
    'a',
    'ORGANIZATION',
    '두 번째 제작사',
    '',
    ['ＳＴＵＤＩＯ　Ａ'],
  );
  const text = '😀 010-1234-5678로 studio a에 전화했다.';
  const auto = await engine.prepare('a', 'auto', 'day', text);
  assert.equal(calls, 0);
  assert.deepEqual(auto.plans, [
    { mentionId: 'm2', action: 'unresolved', evidence: '' },
  ]);
  assert.deepEqual(
    new Set(auto.bundle.mentions[0].candidates.map((c) => c.entity_id)),
    new Set([first.id, second.id]),
  );
  assert.deepEqual(await engine.prepare('a', 'auto', 'day', text), auto);
  await assert.rejects(engine.finalize('a', 'auto'), /confirmation_required/);
  await assert.rejects(engine.roundtrip('a', 'auto'), /request_not_finalized/);
  const reviewed = await engine.prepare('a', 'reviewed', 'day', text, [
    span(text, name, 0, 'ORGANIZATION'),
  ]);
  assert.equal(calls, 1);
  assert.deepEqual(auto.bundle, reviewed.bundle);
  assert.equal(reviewed.plans[0].action, 'existing');
  const wire = await engine.finalize('a', 'auto', [
    { mentionId: 'm2', action: 'existing', entityId: second.id },
  ]);
  assert.equal(
    wire.masked_text,
    `😀 [PHONE_001]로 ${second.token}에 전화했다.`,
  );
  assert.equal(await engine.roundtrip('a', 'auto'), text);
});

test('registry-only collision and detected collision with a reference still use the judge', async (t) => {
  const db = database();
  t.after(() => db.db.close());
  const requests = [];
  const mock = runtime((m, index) => ({
    action: index ? 'link_mention' : 'link_existing',
    target: index ? 'm1' : m.candidates[0].entity_id,
    evidence: m.surface,
  }));
  const decide = mock.decide;
  mock.decide = (bundle) => {
    requests.push(bundle.text);
    return decide(bundle);
  };
  mock.detectEntities = async (text) =>
    text.includes('그분') ? [span(text, '다온')] : [];
  const engine = new BackgroundPipeline(nativeStorage(db), mock);
  await engine.register('a', 'PERSON', '박다온', '', ['다온']);
  await engine.register('a', 'PERSON', '이다온', '', ['다온']);
  const hintText = '다온이 왔다.';
  const hint = await engine.prepare('a', 'hint', 'day', hintText);
  assert.deepEqual(hint.plans, [
    { mentionId: 'm1', action: 'unresolved', evidence: '다온' },
  ]);
  const referenceText = '다온이 왔다. 그분도 웃었다.';
  const mixed = await engine.prepare('a', 'mixed', 'day', referenceText);
  assert.deepEqual(
    mixed.plans.map((p) => p.action),
    ['unresolved', 'unresolved'],
  );
  assert.deepEqual(requests, [hintText, referenceText]);
});

test('early collision still validates the full candidate input budget', async (t) => {
  const db = database();
  t.after(() => db.db.close());
  const mock = runtime(() =>
    assert.fail('must reject over-budget input before the judge'),
  );
  mock.detectEntities = async (text) => [span(text, '다온')];
  const engine = new BackgroundPipeline(nativeStorage(db), mock);
  for (let i = 0; i < 4; i++) {
    const aliases = ['가', '나', '다', '라'].map((c) => c.repeat(990));
    await engine.register('a', 'PERSON', '다온', '', aliases);
  }
  await assert.rejects(
    engine.prepare('a', 'large', 'day', '다온'),
    /link_input_budget_exceeded/,
  );
});

test('새 이름·별칭·대명사와 연락처: 같은 토큰, 이모지 왕복, 전송 계약', async (t) => {
  const { engine, storage } = setup(t, (m, i) => ({
    action: i ? 'link_mention' : 'create_new',
    target: i ? 'm1' : '',
    evidence: m.surface,
  }));
  const text =
    '😀김민수와 민수랑 밥을 먹고 걔가 번호는010-1234-5678, 메일 a@EXAMPLE.com을 줬다';
  const prepared = await engine.prepare('alice', 'r1', 's1', text, [
    span(text, '김민수'),
    span(text, '민수', text.indexOf('김민수') + 3),
  ]);
  assert.equal((await storage.read('alice')).state.entities.length, 0);
  assert.equal(prepared.plans.length, 3);
  const wire = await engine.finalize('alice', 'r1');
  assert.equal((wire.masked_text.match(/\[PERSON_001\]/g) ?? []).length, 3);
  assert.ok(!JSON.stringify(wire).includes('김민수'));
  assert.ok(!JSON.stringify(wire).includes('EXAMPLE.com'));
  assert.deepEqual(Object.keys(wire).sort(), [
    'active_types',
    'entity_refs',
    'masked_text',
    'policy_version',
    'request_id',
    'schema_version',
  ]);
  assert.equal(await engine.roundtrip('alice', 'r1'), text);
  assert.deepEqual(await engine.finalize('alice', 'r1'), wire);
  const entities = (await storage.read('alice')).state.entities;
  assert.deepEqual(
    entities[0].aliases.map((a) => a.surface),
    ['김민수', '민수'],
  );
  assert.equal(entities[0].observations[2].surface, '걔');
  assert.equal(entities[0].status, 'provisional');
});

test('동명이인 분리와 기존 대상 재사용: 이름 일치도 LLM을 거친다', async (t) => {
  let selected;
  let calls = 0;
  const { engine, storage } = setup(t, (m) => {
    calls++;
    assert.equal(m.candidates.length, 2);
    return {
      action: 'link_existing',
      target: selected.id,
      evidence: '동창 김민수',
    };
  });
  const coworker = await engine.register(
    'alice',
    'PERSON',
    '김민수',
    '회사 동료',
  );
  selected = await engine.register('alice', 'PERSON', '김민수', '대학 동창');
  const text = '동창 김민수를 만났다';
  await engine.prepare('alice', 'r1', 's1', text, [span(text, '김민수')]);
  const payload = await engine.finalize('alice', 'r1');
  assert.ok(payload.masked_text.includes(selected.token));
  assert.ok(!payload.masked_text.includes(coworker.token));
  assert.equal(calls, 1);
  assert.equal((await storage.read('alice')).state.entities.length, 2);
});

test('미확정은 저장 전체 롤백, 확인 후에만 한 번 토큰 발급', async (t) => {
  const { engine, storage } = setup(t, (m, i) => ({
    action: i ? 'unresolved' : 'create_new',
    target: '',
    evidence: i ? '' : m.surface,
  }));
  const text = '김민수와 이영희가 왔다';
  await engine.prepare('alice', 'r1', 's1', text, [
    span(text, '김민수'),
    span(text, '이영희'),
  ]);
  await assert.rejects(engine.finalize('alice', 'r1'), /confirmation_required/);
  let state = (await storage.read('alice')).state;
  assert.equal(state.entities.length, 0);
  assert.deepEqual(state.counters, {});
  const confirmation = [{ mentionId: 'm2', action: 'new', label: '동창' }];
  const result = await engine.finalize('alice', 'r1', confirmation);
  assert.equal(await engine.roundtrip('alice', 'r1'), text);
  state = (await storage.read('alice')).state;
  assert.equal(state.entities[0].status, 'provisional');
  assert.equal(state.entities[1].status, 'confirmed');
  assert.equal(state.entities[1].observations[0].source, 'user_confirmed');
  assert.deepEqual(await engine.finalize('alice', 'r1', confirmation), result);
  await assert.rejects(
    engine.finalize('alice', 'r1', [
      { mentionId: 'm2', action: 'existing', entityId: state.entities[0].id },
    ]),
    /confirmation_conflict/,
  );
});

test('별칭 충돌이 후보 예산을 넘으면 자동 확정 보류', async (t) => {
  const { engine } = setup(
    t,
    (m) => ({
      action: 'link_existing',
      target: m.candidates[0].entity_id,
      evidence: m.surface,
    }),
    1,
  );
  await engine.register('alice', 'PERSON', '김민수', '회사');
  await engine.register('alice', 'PERSON', '김민수', '동창');
  const text = '김민수가 왔다';
  const prepared = await engine.prepare('alice', 'r1', 's1', text, [
    span(text, '김민수'),
  ]);
  assert.equal(prepared.plans[0].action, 'unresolved');
  await assert.rejects(engine.finalize('alice', 'r1'), /confirmation_required/);
});

test('추론 중 메모리 변경과 다른 요청 확정은 stale prepare를 거부', async (t) => {
  const native = database();
  t.after(() => native.db.close());
  const storage = nativeStorage(native);
  const rt = runtime();
  const engine = new BackgroundPipeline(storage, rt);
  const other = new BackgroundPipeline(storage, runtime());
  rt.decide = async (bundle) => {
    await other.register('alice', 'PERSON', '이영희');
    return runtime().decide(bundle);
  };
  const text = '김민수가 왔다';
  await assert.rejects(
    engine.prepare('alice', 'r1', 's1', text, [span(text, '김민수')]),
    /stale_registry/,
  );
  assert.equal((await storage.read('alice')).state.requests.length, 0);
  await other.prepare('alice', 'r2', 's1', text, [span(text, '김민수')]);
  await other.prepare('alice', 'r3', 's1', text, [span(text, '김민수')]);
  await other.finalize('alice', 'r2');
  await assert.rejects(other.finalize('alice', 'r3'), /stale_registry/);
});

test('SQLite 재시작·scope 분리·요청 충돌·벡터 캐시', async (t) => {
  const directory = mkdtempSync(join(tmpdir(), 'identity-'));
  const path = join(directory, 'memory.sqlite3');
  let native = database(path);
  let engine = new BackgroundPipeline(nativeStorage(native), runtime());
  const text = '김민수가 왔다';
  await engine.prepare('alice', 'r1', 's1', text, [span(text, '김민수')]);
  const wire = await engine.finalize('alice', 'r1');
  native.db.close();
  native = database(path);
  t.after(() => {
    native.db.close();
    rmSync(directory, { recursive: true, force: true });
  });
  engine = new BackgroundPipeline(
    nativeStorage(native),
    runtime((m) => ({
      action: 'link_existing',
      target: m.candidates[0].entity_id,
      evidence: m.surface,
    })),
  );
  assert.deepEqual(await engine.finalize('alice', 'r1'), wire);
  assert.equal(await engine.roundtrip('alice', 'r1'), text);
  assert.equal(
    (await nativeStorage(native).read('bob')).state.entities.length,
    0,
  );
  await assert.rejects(
    engine.prepare('alice', 'r1', 's1', text + '!', [span(text, '김민수')]),
    /request_id_conflict/,
  );
  await engine.prepare('alice', 'r2', 's1', text, [span(text, '김민수')]);
  assert.ok(
    native.db
      .prepare('SELECT count(*) AS n FROM vectors WHERE scope=?')
      .get('alice').n > 0,
  );
  assert.equal(
    native.db
      .prepare('SELECT count(*) AS n FROM vectors WHERE scope=?')
      .get('bob').n,
    0,
  );
});

test('동시 요청의 CAS 재시도로 draft 유실 방지', async (t) => {
  const { engine, storage } = setup(t);
  const text = '김민수가 왔다';
  await Promise.all(
    ['r1', 'r2'].map((r) =>
      engine.prepare('alice', r, 's1', text, [span(text, '김민수')]),
    ),
  );
  assert.equal((await storage.read('alice')).state.requests.length, 2);
  const results = await Promise.allSettled(
    ['r1', 'r2'].map((r) => engine.finalize('alice', r)),
  );
  assert.equal(results.filter((r) => r.status === 'fulfilled').length, 1);
  assert.equal((await storage.read('alice')).state.entities.length, 1);
});

test('원문 없는 span, 겹침, 연락처 충돌, 토큰 위조 입력 거부', async (t) => {
  const { engine } = setup(t);
  for (const [text, spans] of [
    ['😀김민수', [{ type: 'PERSON', surface: '김민수', start: 2, end: 5 }]],
    ['김민수', [span('김민수', '김민수'), span('김민수', '민수')]],
    ['[PERSON_001] 김민수', []],
    ['010-1234-5678', [span('010-1234-5678', '010-1234-5678')]],
  ])
    await assert.rejects(engine.prepare('alice', 'r1', 's1', text, spans));
});

test('응답 복원은 허용된 사용자 토큰만 사용', async (t) => {
  const { engine } = setup(t);
  const entity = await engine.register('alice', 'PERSON', '김민수');
  await assert.rejects(
    engine.restore('alice', '번호는010-1234-5678', []),
    /generated_unmasked_contact/,
  );
  assert.equal(
    await engine.restore('alice', `${entity.token}와 이야기해 보세요`, [
      entity.token,
    ]),
    '김민수와 이야기해 보세요',
  );
  await assert.rejects(
    engine.restore('bob', entity.token, [entity.token]),
    /generated_token_not_allowed/,
  );
  await assert.rejects(
    engine.restore('alice', '[PERSON_999]', ['[PERSON_999]']),
    /generated_token_not_allowed/,
  );
  await assert.rejects(
    engine.restore('alice', '[PERSON_abc]', []),
    /malformed_token/,
  );
});
