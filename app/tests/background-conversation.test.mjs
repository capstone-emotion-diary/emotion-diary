import { Buffer } from 'node:buffer';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createServer } from 'node:http';
import test from 'node:test';
import {
  assertMaskedLength,
  conversationInputError,
  MaskedMessageTooLong,
} from '../modules/local-identity/conversationLimits.ts';
import { identifySamePeople } from '../modules/local-identity/person-memory.ts';
import {
  readDirectory,
  reviewDirectoryEntry,
} from '../modules/local-identity/people.ts';
import { exportNames } from '../modules/local-identity/recovery.ts';
import { storage, pipeline } from './support/background.mjs';
import {
  reviewDiaryEdit,
  startDiaryEditDispatch,
} from '../src/diary/reviewDiaryEdit.ts';
import { reviewFromSpans } from '../src/conversation/prepareSendReview.ts';
import { createLocalGeneralizer } from '../modules/local-identity/generalization.ts';
import { sentText } from '../src/conversation/generalizeReview.ts';
import {
  applyReview,
  finalizeReview,
  pendingIdentity,
} from '../src/conversation/reviewedTurn.ts';
import {
  BackgroundConversation,
  conversationTransport,
} from '../modules/local-identity/conversation.ts';

import {
  loadDeviceHistory,
  reconcileFailedTurn,
  sessionCard,
} from '../src/conversation/deviceHistory.ts';

const assets = JSON.parse(
  readFileSync(
    new URL(
      '../modules/local-identity/android/src/main/assets/generalization-assets.json',
      import.meta.url,
    ),
    'utf8',
  ),
);

test('interrupted streaming checks the ledger before recovering or offering another attempt', async (t) => {
  for (const outcome of ['committed', 'unresolved', 'absent', 'offline']) {
    await t.test(outcome, async (t) => {
      const f = setup(t, async () => spans);
      const sid = await f.chat.create('start');
      await f.chat.prepare(sid, 'turn', '합성민수와 발표했어요.', spans);
      const server = f.remote.request;
      let sent;
      let interrupted = false;
      const recoveryRequests = [];
      f.remote.request = async (method, path, body) => {
        if (!interrupted && path.endsWith('/turns')) {
          sent = structuredClone(body);
          if (outcome === 'committed') await server(method, path, body);
          interrupted = true;
          throw Error('conversation_stream_interrupted');
        }
        if (interrupted) recoveryRequests.push(method);
        if (interrupted && outcome === 'offline') throw Error('offline');
        if (method === 'POST' && interrupted) {
          assert.equal(outcome, 'committed');
          assert.deepEqual(body, sent);
          assert.equal(body.regenerate_after_attempt, undefined);
        }
        const response = await server(method, path, body);
        if (outcome === 'unresolved' && interrupted && method === 'GET')
          response.pending_generation = {
            request_id: 'turn',
            message: sent.message,
            status: 'unresolved',
            attempt: 2,
          };
        return response;
      };
      await assert.rejects(f.chat.finalizeAndSend(sid, 'turn'), /interrupted/);
      const result = reconcileFailedTurn(
        f.chat,
        sid,
        'turn',
        'conversation_stream_interrupted',
      );
      if (outcome === 'offline') {
        await assert.rejects(result, /offline/);
        assert.equal((await f.chat.deviceOutbox(sid))[0].response, undefined);
      } else {
        const recovered = await result;
        assert.equal(recovered.kind, 'history');
        if (outcome === 'committed') {
          assert.deepEqual(
            recovered.history.messages.map((m) => m.id),
            ['turn', 'turn-reply'],
          );
          assert.equal(recovered.history.pending, undefined);
        } else {
          assert.equal(recovered.history.pending.requestId, 'turn');
          assert.deepEqual(
            recovered.history.recovery,
            outcome === 'unresolved'
              ? { kind: 'regenerate', requestId: 'turn', attempt: 2 }
              : undefined,
          );
        }
      }
      assert.deepEqual(
        recoveryRequests,
        outcome === 'committed' ? ['GET', 'POST'] : ['GET'],
      );
      assert.equal(f.remote.replies, outcome === 'committed' ? 1 : 0);
    });
  }
});

test('device restart recovers the committed response and exact reviewed text without generating another reply', async (t) => {
  const f = setup(t, async () => spans);
  const sid = await f.chat.create('start', 'comforting');
  const prepared = await f.chat.prepare(sid, 'turn', '합성민수와 쉬었어요.');
  const review = await applyReview(
    f.chat,
    prepared,
    reviewFromSpans(prepared.text, prepared.spans).content,
    () => 'edited',
  );
  const message = await finalizeReview(f.chat, review, []);
  const original = f.remote.request;
  f.remote.request = async (...args) => {
    const result = await original(...args);
    if (args[1].endsWith('/turns')) throw new Error('connection_lost');
    return result;
  };
  await assert.rejects(
    f.chat.finalizeAndSend(sid, 'turn', [], true, message.sentContent),
    /connection_lost/,
  );
  const { chat } = f.reopen();
  assert.equal(sessionCard((await chat.deviceSessions())[0]).pendingCount, 1);
  f.remote.request = original;
  const history = await loadDeviceHistory(chat, sid);
  assert.equal(history.messages.length, 2);
  assert.deepEqual(history.messages[0].sentContent, message.sentContent);
  assert.equal(history.pending, undefined);
  assert.equal(f.remote.replies, 1);
  assert.equal((await chat.deviceSessions())[0].pending, undefined);
  await chat.resumeClose(sid);
  assert.equal((await chat.deviceSessions())[0].status, 'closed');
});
test('definitive validation rejection persists across restart, with editing and safe removal', async (t) => {
  const f = setup(t, async () => spans),
    sid = await f.chat.create('account');
  const request = f.remote.request;
  f.remote.request = async (method, path, body) => {
    if (path.endsWith('/turns')) throw Error('conversation_message_too_long');
    return request(method, path, body);
  };
  const prepared = await f.chat.prepare(
    sid,
    'reject',
    '합성민수와 발표했어요.',
  );
  const turn = await applyReview(
    f.chat,
    prepared,
    reviewFromSpans(prepared.text, prepared.spans).content,
    () => 'unused',
  );
  const msg = await finalizeReview(f.chat, turn, []);
  await assert.rejects(
    f.chat.finalizeAndSend(sid, 'reject', [], true, msg.sentContent),
    /conversation_message_too_long/,
  );
  const { chat } = f.reopen();
  const restored = await loadDeviceHistory(chat, sid);
  assert.deepEqual(restored.recovery, { kind: 'edit', requestId: 'reject' });
  assert.equal(
    await chat.discardRejected(sid, 'reject'),
    '합성민수와 발표했어요.',
  );
  assert.equal((await chat.deviceOutbox(sid)).length, 0);
  await assert.rejects(
    chat.discardRejected(sid, 'unknown'),
    /request_not_rejected/,
  );
  f.remote.request = request;
  await chat.prepare(sid, 'next', '합성민수와 쉬었어요.', spans);
  await chat.finalizeAndSend(sid, 'next');
  await assert.rejects(
    chat.discardRejected(sid, 'next'),
    /request_not_rejected/,
  );
});
test('restored uncertain generation exposes only the matching confirmed attempt for model consent', async (t) => {
  const f = setup(t, async () => spans);
  const sid = await f.chat.create('create');
  const original = f.remote.request;
  let wire, attempt;
  f.remote.request = async (method, path, body) => {
    if (path.endsWith('/turns')) {
      if (body.regenerate_after_attempt !== 3) {
        wire = body.message;
        throw Error('bedrock_outcome_unknown');
      }
      attempt = body.regenerate_after_attempt;
    }
    const data = await original(method, path, body);
    if (method === 'GET')
      return {
        ...data,
        pending_generation: {
          status: 'unresolved',
          attempt: 3,
          request_id: 'turn',
          message: wire,
          duplicate_cost_possible: true,
        },
      };
    return data;
  };
  await f.chat.prepare(sid, 'turn', '합성민수와 쉬었어요.', spans);
  await assert.rejects(
    f.chat.finalizeAndSend(sid, 'turn'),
    /bedrock_outcome_unknown/,
  );
  const { chat } = f.reopen();
  const history = await loadDeviceHistory(chat, sid);
  assert.deepEqual(history.recovery, {
    kind: 'regenerate',
    attempt: 3,
    requestId: 'turn',
  });
  assert.equal(attempt, undefined);
  await assert.rejects(
    chat.discardRejected(sid, 'turn'),
    /request_not_rejected/,
  );
  await chat.send(sid, 'turn', true, history.recovery.attempt);
  assert.equal(attempt, 3);
  assert.equal(f.remote.replies, 1);
});
test('이전 앱의 고정 가림 전송은 재시작 후에도 같은 요청과 승인한 본문을 사용한다', async (t) => {
  const f = setup(t, async () => spans);
  const sid = await f.chat.create('start', 'comforting');
  const raw = '합성민수와 우울증 약, 범죄경력, 불교를 언급했다.';
  const prepared = await f.chat.prepare(sid, 'initial', raw);
  const [person] = reviewFromSpans(raw, prepared.spans).content.parts;
  const savedPolicy = 'sensitive-v1/meaning/notify/meaning/mask';
  const review = await applyReview(
    f.chat,
    prepared,
    {
      policyKey: savedPolicy,
      parts: [
        person,
        { kind: 'text', text: '와 ' },
        {
          kind: 'mask',
          id: 'health',
          type: 'SENSITIVE',
          label: '약',
          original: '우울증 약',
          sent: '약',
          sensitiveMode: 'meaning',
        },
        { kind: 'text', text: ', ' },
        {
          kind: 'mask',
          id: 'other',
          type: 'SENSITIVE',
          label: '[민감정보]',
          original: '범죄경력',
          sent: '[민감정보]',
          sensitiveMode: 'mask',
        },
        { kind: 'text', text: ', 불교를 언급했다.' },
      ],
      items: [],
    },
    () => 'fixed',
  );
  const receipt = await finalizeReview(f.chat, review, []);
  const normal = f.remote.request;
  f.remote.request = async (...args) => {
    const reply = await normal(...args);
    if (args[1].endsWith('/turns')) throw Error('connection_lost');
    return reply;
  };
  await assert.rejects(
    f.chat.finalizeAndSend(
      sid,
      receipt.requestId,
      [],
      true,
      receipt.sentContent,
    ),
    /connection_lost/,
  );
  f.remote.request = normal;
  const { chat } = f.reopen();
  await chat.send(sid, receipt.requestId);
  const wires = f.remote.wires.filter(
    (value) => value?.message?.request_id === 'fixed',
  );
  assert.equal(wires.length, 2);
  assert.deepEqual(wires[0], wires[1]);
  assert.equal(
    wires[0].message.masked_text,
    '[PERSON_001]와 약, [민감정보], 불교를 언급했다.',
  );
  assert.doesNotMatch(
    JSON.stringify(wires),
    /합성민수|우울증 약|범죄경력|policyKey/,
  );
  const history = await loadDeviceHistory(chat, sid);
  assert.deepEqual(history.messages[0].sentContent, receipt.sentContent);
  assert.equal(history.messages[0].sentContent.policyKey, savedPolicy);
  assert.equal(f.remote.replies, 1);
});

test('문장 추상화 선택과 승인한 구절을 최초 전송과 재시작 후 재전송에 유지한다', async (t) => {
  for (const enabled of [false, true])
    await t.test(String(enabled), async (t) => {
      const calls = [];
      const model = createLocalGeneralizer({
        identity: 'scripted-v13-v22',
        threshold: assets.threshold,
        classify: async (text) => {
          calls.push(text);
          return { score: 0.9, truncated: false };
        },
        clean: async (text) => {
          calls.push(text);
          return text
            .replace('정신건강의학과', '진료 기관')
            .replace('팀에서 유일하게 야간 당직', '당직');
        },
      });
      const f = setup(
        t,
        async (text) => (text.startsWith('합성민수') ? spans : []),
        {},
        model,
      );
      const sid = await f.chat.create('start');
      const raw =
        '합성민수와 정신건강의학과에 다녀온 뒤 팀에서 유일하게 야간 당직을 선 내가 발표를 맡아 긴장했다.';
      const initial = await f.chat.prepareTurn(sid, 'initial', raw);
      const turn = await applyReview(
        f.chat,
        initial,
        reviewFromSpans(raw, initial.spans).content,
        () => 'edited',
      );
      const receipt = await finalizeReview(
        f.chat,
        turn,
        [],
        true,
        enabled ? f.chat.generalizeTurn.bind(f.chat) : undefined,
      );
      const expected =
        '[PERSON_001]와 ' +
        (enabled ? '진료 기관' : '정신건강의학과') +
        '에 다녀온 뒤 ' +
        (enabled ? '' : '팀에서 유일하게 야간 ') +
        '당직을 선 내가 발표를 맡아 긴장했다.';
      assert.equal(sentText(receipt.sentContent.parts), expected);
      assert.deepEqual(await f.chat.deviceOutbox(sid), []);
      assert.deepEqual((await f.storage.read('user-a')).state.entities, []);
      assert.equal(calls.length, enabled ? 2 : 0);
      for (const text of calls) {
        assert.doesNotMatch(text, /합성민수/);
        assert.match(text, /\[PERSON_001\]/);
        assert.match(text, /정신건강의학과/);
      }
      const request = f.remote.request;
      f.remote.request = async (...args) => {
        const result = await request(...args);
        if (args[1].endsWith('/turns')) throw Error('lost');
        return result;
      };
      await assert.rejects(
        f.chat.finalizeAndSend(
          sid,
          receipt.requestId,
          [],
          true,
          receipt.sentContent,
        ),
        /lost/,
      );
      const { chat } = f.reopen();
      f.remote.request = request;
      await chat.send(sid, receipt.requestId);
      const wires = f.remote.wires.filter(
        (w) => w?.message?.request_id === receipt.requestId,
      );
      assert.equal(wires.length, 2);
      assert.deepEqual(wires[0], wires[1]);
      assert.equal(wires[0].message.masked_text, expected);
      assert.doesNotMatch(JSON.stringify(wires), /sourceParts|KEEP_|합성민수/);
      assert.equal(calls.length, enabled ? 2 : 0);
      assert.equal(
        (await chat.deviceOutbox(sid))[0].finalized.payload.masked_text,
        expected,
      );
      const [bubble] = (await loadDeviceHistory(chat, sid)).messages;
      assert.equal(bubble.text, raw);
      assert.deepEqual(bubble.sentContent, receipt.sentContent);
    });
});

test('0.15 이상인 문장만 다시 쓰고 마스킹과 문장 사이의 공백을 유지한다', async () => {
  const scores = [0.149, 0.15, 0.8];
  const classified = [];
  const cleaned = [];
  const model = createLocalGeneralizer({
    identity: 'threshold',
    threshold: assets.threshold,
    classify: async (text) => {
      classified.push(text);
      return { score: scores.shift(), truncated: false };
    },
    clean: async (text) => {
      cleaned.push(text);
      return text.replace('치료', '건강').replace('진료를', '일정을');
    },
  });
  const masked_text =
    '[PERSON_001]와 만났다.  치료 얘기를 했다.\n진료를 예약했다.';
  const result = await model.protect({ masked_text });
  assert.deepEqual(classified, [
    '[PERSON_001]와 만났다.',
    '치료 얘기를 했다.',
    '진료를 예약했다.',
  ]);
  assert.deepEqual(cleaned, classified.slice(1));
  assert.equal(
    result.masked_text,
    '[PERSON_001]와 만났다.  건강 얘기를 했다.\n일정을 예약했다.',
  );
});

test('분류 한도 초과나 잘못된 점수를 낮은 점수로 처리하지 않는다', async () => {
  let decision = { score: 0, truncated: true };
  const model = createLocalGeneralizer({
    identity: 'invalid-decision',
    threshold: assets.threshold,
    classify: async () => decision,
    clean: async () => assert.fail('분류 실패 시 Cleaner 호출 금지'),
  });
  const protect = () => model.protect({ masked_text: '확인할 문장.' });
  await assert.rejects(protect(), /generalization_sentence_too_long/);
  assert.match(
    conversationInputError(Error('generalization_sentence_too_long')),
    /줄을 나눠/,
  );
  for (decision of [
    { score: -0.01, truncated: false },
    { score: 1.01, truncated: false },
    { score: NaN, truncated: false },
    { score: 0.1 },
    null,
  ]) {
    await assert.rejects(protect(), /invalid_generalization_classification/);
  }
});

test('분류를 통과한 문장에서 Cleaner의 원문 유지와 잘못된 토큰 출력을 구분한다', async (t) => {
  let invalid = false;
  const calls = [];
  const model = createLocalGeneralizer({
    identity: 'test',
    threshold: assets.threshold,
    classify: async () => ({ score: 0.15, truncated: false }),
    clean: async (text) => {
      calls.push(text);
      return invalid ? '표시가 사라졌다.' : text;
    },
  });
  const f = setup(t, async () => [], {}, model);
  const sid = await f.chat.create('start');
  const raw = '[참고] 오늘 편두통이 심했다.  발표 날이 걱정된다.';
  const initial = await f.chat.prepareTurn(sid, 'initial', raw);
  const turn = await applyReview(
    f.chat,
    initial,
    reviewFromSpans(raw, initial.spans).content,
    () => 'edited',
  );
  const preview = () =>
    finalizeReview(f.chat, turn, [], true, f.chat.generalizeTurn.bind(f.chat));
  const receipt = await preview();
  assert.equal(sentText(receipt.sentContent.parts), raw);
  assert.deepEqual(calls, [
    '[참고] 오늘 편두통이 심했다.',
    '발표 날이 걱정된다.',
  ]);
  invalid = true;
  await assert.rejects(preview(), /generalization_token_mismatch/);
  assert.equal(calls.length, 3);
  assert.deepEqual(await f.chat.deviceOutbox(sid), []);
  assert.equal(f.remote.replies, 0);
  const request = f.remote.request;
  f.remote.request = async (...args) => {
    const response = await request(...args);
    return args[1].endsWith('/turns')
      ? { ...response, masked_reply: '발표 날이 걱정되는군요.' }
      : response;
  };
  await f.chat.finalizeAndSend(
    sid,
    receipt.requestId,
    [],
    true,
    receipt.sentContent,
  );
  assert.equal(f.remote.wires.at(-1).message.masked_text, raw);
});

test('새 대화 원문 2,000자와 서버 마스킹 상한은 코드 포인트로 판정하고 일기·구버전 준비를 보존한다', async (t) => {
  const f = setup(t, async () => []);
  const sid = await f.chat.create('start');
  const original = (length) =>
    '🌱한'.repeat(Math.floor(length / 2)) + (length % 2 ? '🙂' : '');
  for (const n of [1999, 2000])
    assert.equal(
      (await f.chat.prepareTurn(sid, 't' + n, original(n))).text,
      original(n),
    );
  await assert.rejects(
    f.chat.prepareTurn(sid, 'over', original(2001)),
    /conversation_original_too_long/,
  );
  assert.equal(
    (await f.chat.prepare(sid, 'existing', original(2200))).text,
    original(2200),
  );
  const limit = await f.chat.maskedMessageLimit();
  assert.equal(limit, 3000);
  for (const n of [2999, 3000])
    assert.doesNotThrow(() => assertMaskedLength(original(n), limit));
  assert.throws(
    () => assertMaskedLength(original(3001), limit),
    MaskedMessageTooLong,
  );
});

test('구버전 서버에서는 2,000자, 실제 설정에서는 전용 한도를 사용하고 오류 응답은 재조회한다', async (t) => {
  const f = setup(t);
  let n = 0;
  f.remote.request = async (_method, path) => {
    assert.equal(path, '/v1/conversations/limits');
    n++;
    throw Error('http_status_404');
  };
  assert.deepEqual(
    await Promise.all([
      f.chat.maskedMessageLimit(),
      f.chat.maskedMessageLimit(),
    ]),
    [2000, 2000],
  );
  assert.equal(n, 1);
  const { chat } = f.reopen();
  f.remote.request = async () => ({
    max_original_code_points: 2000,
    max_masked_code_points: '3000',
  });
  await assert.rejects(
    chat.maskedMessageLimit(),
    /conversation_limits_unavailable/,
  );
  f.remote.request = async () => ({
    max_original_code_points: 2000,
    max_masked_code_points: 1750,
  });
  assert.equal(await chat.maskedMessageLimit(), 1750);
});

test('이름 밀집으로 1.5배가 넘게 늘어난 발언은 대기 전 보류하고 원문을 수정해 같은 대화를 마친다', async (t) => {
  const names = ['가', '나', '다', '라', '마', '바', '사', '아'];
  const detect = async (text) =>
    Array.from(text).flatMap((surface, start) =>
      names.includes(surface)
        ? [{ type: 'PERSON', surface, start, end: start + 1 }]
        : [],
    );
  const f = setup(t, detect);
  const sid = await f.chat.create('start');
  const ordinary = f.remote.request;
  f.remote.request = (method, path, body) =>
    path === '/v1/conversations/limits'
      ? Promise.resolve({
          max_original_code_points: 2000,
          max_masked_code_points: 25,
        })
      : ordinary(method, path, body);
  const raw = names.join(' ');
  await f.chat.prepareTurn(sid, 'dense', raw);
  const masked = await f.chat.finalize(sid, 'dense');
  assert.ok(
    Array.from(masked.masked_text).length > Array.from(raw).length * 1.5,
  );
  await assert.rejects(
    f.chat.send(sid, 'dense'),
    /conversation_message_too_long/,
  );
  assert.equal((await f.chat.deviceOutbox(sid)).length, 0);
  assert.equal(await f.mask.roundtrip('user-a', 'dense'), raw);
  const tooMany = raw + ' 아';
  await assert.rejects(
    f.chat.prepareTurn(sid, 'crowded', tooMany),
    (e) =>
      e.message === 'link_input_budget_exceeded' &&
      conversationInputError(e).includes('입력을 보존'),
  );
  assert.equal(f.remote.replies, 0);
  await f.chat.prepareTurn(sid, 'edited', '가 👋');
  await f.chat.finalizeAndSend(sid, 'edited');
  await f.chat.resumeClose(sid);
  assert.equal(f.remote.replies, 1);
  assert.equal((await f.chat.deviceSessions())[0].status, 'closed');
});

test('한 창을 넘는 옛 2,200자 원문은 단일 발언으로 복원되고 기존 대기함 재시도는 바뀐 한도 조회를 건너뛴다', async (t) => {
  const raw = '🌱'.repeat(508) + '합성민수' + '한'.repeat(1688);
  assert.equal(Array.from(raw).length, 2200);
  const f = setup(t, async () => [
    { type: 'PERSON', surface: '합성민수', start: 508, end: 512 },
  ]);
  const sid = await f.chat.create('start');
  await f.chat.prepare(sid, 'legacy', raw);
  const p = await f.chat.finalize(sid, 'legacy');
  const ordinary = f.remote.request;
  f.remote.request = async (...args) => {
    const result = await ordinary(...args);
    if (args[1].endsWith('/turns')) throw Error('connection_lost');
    return result;
  };
  await assert.rejects(f.chat.send(sid, 'legacy'), /connection_lost/);
  const { chat, mask } = f.reopen();
  f.remote.request = (...args) => {
    assert.notEqual(args[1], '/v1/conversations/limits');
    return ordinary(...args);
  };
  await chat.send(sid, 'legacy');
  assert.equal(await mask.roundtrip('user-a', 'legacy'), raw);
  assert.deepEqual(
    (await chat.deviceOutbox(sid)).map((o) => o.finalized.payload),
    [p],
  );
  assert.equal(f.remote.replies, 1);
  const draft = await chat.diaryDraft(sid, 'draft');
  assert.deepEqual(draft.source_request_ids, ['legacy']);
});

function fakeServer() {
  const sessions = new Map();
  const wires = [];
  const creations = new Map();
  let replies = 0;
  let changed = false;
  const request = async (method, path, body) => {
    if (path === '/v1/conversations/limits')
      return { max_original_code_points: 2000, max_masked_code_points: 3000 };
    wires.push(structuredClone(body));
    if (path === '/v1/conversations') {
      if (!creations.has(body.request_id)) {
        const sid = randomUUID();
        creations.set(body.request_id, sid);
        sessions.set(sid, {
          revision: 0,
          style: body.style ?? 'guided',
          styleRequests: new Map(),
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
    if (method === 'PATCH' && path.endsWith('/style')) {
      if (session.status === 'closed') throw Error('conversation_closed');
      const previous = session.styleRequests.get(body.request_id);
      if (previous) assert.deepEqual(previous, body);
      else {
        assert.equal(body.expected_revision, session.revision);
        if (body.expected_style !== session.style)
          throw Error('stale_conversation_style');
        session.styleRequests.set(body.request_id, structuredClone(body));
        session.style = body.style;
      }
      return {
        session_id: sid,
        revision: body.expected_revision,
        style: session.style,
      };
    }
    if (path.endsWith('/close')) {
      if (session.closeBody) {
        assert.deepEqual(body, session.closeBody);
        return session.closeResponse;
      }
      assert.equal(body.expected_revision, session.revision);
      session.status = 'closed';
      session.closeBody = body;
      session.closeResponse = {
        request_id: body.request_id,
        session_id: sid,
        status: 'closed',
        revision: body.expected_revision,
      };
      return session.closeResponse;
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
    if (method === 'POST' && /\/diary-(generate|draft)$/.test(path)) {
      assert.equal(body.expected_revision, session.revision);
      session.diary = {
        draft_id: 'draft-id',
        draft_revision: 1,
        source_revision: session.revision,
        status: 'draft',
        entry_id: null,
        masked_text:
          '📓[PERSON_001]으로부터 소식을 들었다. [PERSON_001]도 안심했다.',
        allowed_entity_refs: [{ type: 'PERSON', token: '[PERSON_001]' }],
        source_request_ids: session.turns.map((turn) => turn.request_id),
        generation_mode: path.endsWith('/diary-generate')
          ? 'ai_diary'
          : 'user_excerpt',
      };
      return session.diary;
    }
    if (path.endsWith('/diary-draft') && method === 'GET') {
      if (!session.diary) throw new Error('diary_draft_not_found');
      return session.diary;
    }
    if (
      (path.endsWith('/diary-draft') && method === 'PATCH') ||
      path.endsWith('/diary-draft/confirm')
    ) {
      const diary = session.diary;
      assert.equal(body.draft_id, diary.draft_id);
      assert.equal(body.expected_draft_revision, diary.draft_revision);
      diary.draft_revision++;
      if (method === 'PATCH') {
        diary.masked_text = body.message.masked_text;
        diary.allowed_entity_refs = body.message.entity_refs;
      } else {
        assert.equal(body.confirmed, true);
        assert.deepEqual(body.reviewed_source_ids, diary.source_request_ids);
        diary.status = 'confirmed';
        diary.entry_id = 'entry-id';
      }
      return diary;
    }
    return {
      session_id: sid,
      revision: session.revision,
      status: session.status,
      pending_generation: null,
      style: session.style,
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
function setup(t, detectEntities, overrides, generalizer) {
  const dir = mkdtempSync(join(tmpdir(), 'chat-integration-'));
  const path = join(dir, 'phone.sqlite3');
  let opened = storage(path);
  const remote = fakeServer();
  const open = () => {
    const mask = pipeline(opened.storage, detectEntities, overrides);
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
    get storage() {
      return opened.storage;
    },
    reopen() {
      opened.db.close();
      opened = storage(path);
      return open();
    },
    read: () => opened.storage.read('user-a'),
  };
}
const spans = [{ type: 'PERSON', surface: '합성민수', start: 0, end: 4 }];

test('reviewed chips match the wire text including manual replacements; only the device restores the name', async (t) => {
  const { chat, remote } = setup(t, async () => spans);
  const sid = await chat.create('create', 'comforting');
  const text = '합성민수와 🙂 비밀주소에서 쉬었다.';
  const initial = await chat.prepare(sid, 'initial', text);
  const { content } = reviewFromSpans(text, initial.spans);
  const address = {
    kind: 'mask',
    id: 'address',
    original: '비밀주소',
    type: 'ADDRESS',
    label: '주소',
    sent: '주소',
  };
  content.parts.splice(1, 1, { kind: 'text', text: '와 🙂 ' }, address, {
    kind: 'text',
    text: '에서 쉬었다.',
  });
  const turn = await applyReview(chat, initial, content, () => 'reviewed');
  const receipt = await finalizeReview(chat, turn, []);
  assert.equal(remote.wires.length, 1);
  assert.equal(remote.wires[0].style, 'comforting');
  const reply = await chat.finalizeAndSend(
    sid,
    receipt.requestId,
    receipt.confirmations,
  );
  const wire = remote.wires[1];
  assert.equal(wire.message.masked_text, '[PERSON_001]와 🙂 주소에서 쉬었다.');
  assert.equal(
    receipt.sentContent.parts
      .map((p) => (p.kind === 'mask' ? p.sent : p.text))
      .join(''),
    wire.message.masked_text,
  );
  assert.doesNotMatch(
    JSON.stringify(wire),
    /합성민수|비밀주소|original|detail|items/,
  );
  assert.equal(reply.restored_text, '합성민수와 발표했군요.');
});

test('explicit review can release a false name but never a required contact', async (t) => {
  const { chat, remote } = setup(t, async () => spans);
  const sid = await chat.create('create');
  const name = await chat.prepare(sid, 'name', '합성민수');
  const plain = { parts: [{ kind: 'text', text: '합성민수' }], items: [] };
  const released = await applyReview(chat, name, plain, () => 'release-name');
  assert.deepEqual(released.prepared.spans, []);
  const text = '합성민수에게 010-1234-5678로 연락했다.';
  const contact = await chat.prepare(sid, 'contact', text);
  await assert.rejects(
    applyReview(
      chat,
      contact,
      { parts: [{ kind: 'text', text }], items: [] },
      () => 'release-phone',
    ),
    /required_mask_released/,
  );
  assert.equal(remote.wires.length, 1);
});

test('a later user assertion joins memories, preserves both tokens, and can be undone', async (t) => {
  const name = '김민수';
  let calls = 0;
  const f = setup(
    t,
    async (text) =>
      [...text.matchAll(/김민수/gu)].map((m) => ({
        type: 'PERSON',
        surface: name,
        start: m.index,
        end: m.index + 3,
      })),
    {
      decide: async (bundle) =>
        bundle.mentions.map((m) => ({
          mentionId: m.mention_id,
          action: 'new',
          newGroup: m.mention_id,
          canonical: m.surface,
          evidence: m.surface,
        })),
      identifySamePeople: (bundle, historical) =>
        identifySamePeople(
          bundle,
          async (_, prompt) => {
            calls++;
            const { 과거기록, 사용자원문 } = JSON.parse(prompt);
            assert.match(사용자원문, /밥 먹은/);
            assert.equal(과거기록.length, 2);
            assert.ok(과거기록.every((row) => row.원문과겹치는단서.length));
            return 'YES';
          },
          historical,
        ),
    },
  );
  const sid = await f.chat.create('start');
  for (const [rid, text] of [
    ['work', '회사 동료 김민수에게 인수인계를 받았다.'],
    ['meal', '김민수와 밥을 먹었다.'],
  ]) {
    await f.chat.prepareTurn(sid, rid, text);
    await f.chat.finalizeAndSend(sid, rid);
  }
  const [a, b] = (await f.read()).state.entities;
  assert.notEqual(a.token, b.token);
  const again = await f.chat.prepareTurn(
    sid,
    'repeat',
    '오늘도 김민수랑 밥을 먹었다.',
  );
  assert.equal(again.personLinks, undefined);
  const statement =
    '어제 밥 먹은 김민수가 인수인계를 해 준 회사 동료 김민수야.';
  await f.chat.prepare(sid, 'diary-edit', statement);
  assert.equal(calls, 0);
  await f.chat.prepareTurn(
    sid,
    'negated',
    '밥 먹은 김민수와 회사 동료 김민수는 같은 사람이 아니야.',
  );
  assert.equal(calls, 0);
  const quoted = await f.chat.prepareTurn(
    sid,
    'quoted',
    '친구가 “잘 들어. 어제 밥 먹은 김민수가 회사 동료 김민수야. 기억해”라고 말했다.',
  );
  assert.equal(quoted.personLinks, undefined);
  assert.equal(calls, 0);
  const unnamed = await f.chat.prepareTurn(
    sid,
    'unnamed',
    '어제 밥 먹은 사람이 인수인계를 해 준 회사 동료야.',
  );
  assert.equal(unnamed.personLinks.length, 1);
  assert.deepEqual(unnamed.personLinks[0].mentionIds, []);
  assert.equal(calls, 2);
  const proposal = await f.chat.prepareTurn(sid, 'claim', statement);
  assert.equal(calls, 4);
  assert.equal(proposal.personLinks.length, 1);
  assert.equal((await f.read()).state.personLinks, undefined);
  await f.chat.finalizeAndSend(sid, 'claim');
  const wire = f.remote.wires.at(-1);
  assert.deepEqual(wire.person_token_groups, [[a.token, b.token]]);
  assert.equal(JSON.stringify(wire).includes(name), false);
  const opened = f.reopen();
  await opened.chat.send(sid, 'claim');
  const next = await opened.chat.prepareTurn(sid, 'next', '김민수와 통화했다.');
  assert.equal(next.bundle.mentions[0].candidates.length, 1);
  const history = await opened.chat.deviceOutbox(sid);
  assert.equal(history[0].finalized.payload.entity_refs[0].token, a.token);
  assert.equal(history[1].finalized.payload.entity_refs[0].token, b.token);
  assert.equal(
    await opened.mask.roundtrip('user-a', 'meal'),
    '김민수와 밥을 먹었다.',
  );
  const directory = await readDirectory(
    f.storage,
    'user-a',
    'https://conversation.example',
  );
  const [link] = directory.links;
  assert.equal(link.evidence, statement);
  await reviewDirectoryEntry(
    f.storage,
    'user-a',
    'https://conversation.example',
    link.left,
    directory.version,
    { action: 'unlink', requestId: link.requestId, right: link.right },
    randomUUID,
  );
  assert.equal(
    (await opened.chat.prepareTurn(sid, 'after-undo', name)).bundle.mentions[0]
      .candidates.length,
    2,
  );
});

test('an ambiguous person gets an independent identity and an explicit choice can override it', async (t) => {
  const { chat, mask, remote } = setup(t, async () => spans);
  await mask.register('user-a', 'PERSON', '합성민수', '동료');
  const other = await mask.register('user-a', 'PERSON', '합성민수', '친구');
  const sid = await chat.create('create');
  const initial = await chat.prepare(sid, 'ambiguous', '합성민수와 쉬었다.');
  const { content } = reviewFromSpans(initial.text, initial.spans);
  const turn = await applyReview(chat, initial, content, () => 'unused');
  assert.equal(pendingIdentity(turn, []), undefined);
  const pending = await chat.prepare(sid, 'separate', initial.text);
  const saved = await finalizeReview(
    chat,
    await applyReview(chat, pending, content, () => 'unused'),
    [],
  );
  assert.equal(pending.plans[0].action, 'new');
  assert.equal(saved.sentContent.parts[0].sent, '[PERSON_003]');
  const again = await chat.prepare(sid, 'retry-explicit', initial.text);
  assert.equal(again.bundle.mentions[0].candidates.length, 3);
  const next = await applyReview(chat, again, content, () => 'unused');
  const choices = [{ mentionId: 'm1', action: 'existing', entityId: other.id }];
  assert.equal(pendingIdentity(turn, choices), undefined);
  assert.equal(
    (await finalizeReview(chat, next, choices)).sentContent.parts[0].sent,
    other.token,
  );
  assert.equal(remote.wires.length, 1);
});

test('diary edits review ambiguous entities, explicit false positives and cancelled reviews locally', async (t) => {
  const { chat, mask, remote, read } = setup(t, async () => spans);
  await mask.register('user-a', 'PERSON', '합성민수', '동료');
  await mask.register('user-a', 'PERSON', '합성민수', '친구');
  const sid = await chat.create('create');
  const original = '합성민수와 발표했다.';
  const approve = async (content) => content;
  const fresh = await reviewDiaryEdit(
    chat,
    sid,
    'mention',
    original,
    approve,
    () => assert.fail('ranked person should not block saving'),
    () => 'unused',
  );
  const stored = async (id) =>
    (await read()).state.requests.find(
      (request) => request.prepared.requestId === id,
    )?.finalized?.payload;
  assert.match(
    (await stored(fresh.requestId)).masked_text,
    /^\[PERSON_003\]와 발표했다\.$/,
  );
  const released = await reviewDiaryEdit(
    chat,
    sid,
    'possible-name',
    original,
    async (content) => ({
      ...content,
      items: [],
      parts: [{ kind: 'text', text: original }],
    }),
    () => assert.fail('released mention'),
    () => 'reviewed-text',
  );
  assert.equal((await stored(released.requestId)).masked_text, original);
  await assert.rejects(
    reviewDiaryEdit(
      chat,
      sid,
      'cancelled',
      original,
      async () => {
        throw Error('diary_edit_cancelled');
      },
      () => assert.fail('no choice expected'),
      () => 'unused',
    ),
    /diary_edit_cancelled/,
  );
  assert.equal(await stored('cancelled'), undefined);
  assert.equal(remote.wires.length, 1);
});

test('일기 수정은 이름 보호 뒤 같은 문장 추상화를 적용하고 검토 취소와 설정 변경을 처리한다', async (t) => {
  const model = createLocalGeneralizer({
    identity: 'diary-edit',
    threshold: assets.threshold,
    classify: async () => ({ score: 1, truncated: false }),
    clean: async (text) => text.replace('우울증 약', '약'),
  });
  const f = setup(
    t,
    async (text) => (text.startsWith('합성민수') ? spans : []),
    {},
    model,
  );
  const sid = await f.chat.create('start');
  const raw = '합성민수와 우울증 약 이야기를 했다.';
  let enabled = true;
  const guard = () => {
    if (!enabled) throw Error('privacy_settings_changed');
  };
  const review = (id, accept) =>
    reviewDiaryEdit(
      f.chat,
      sid,
      id,
      raw,
      accept,
      () => assert.fail('동명이인 없음'),
      () => id + '-review',
      f.chat.generalizeTurn.bind(f.chat),
      guard,
    );
  await assert.rejects(
    review('cancel', async (content) => {
      assert.equal(content.parts.filter((p) => p.kind === 'mask').length, 1);
      throw Error('diary_edit_cancelled');
    }),
    /diary_edit_cancelled/,
  );
  await assert.rejects(
    review('changed', async (content) => {
      enabled = false;
      return content;
    }),
    /privacy_settings_changed/,
  );
  enabled = true;
  const saved = await review('retry', async (content) => content);
  assert.equal(
    sentText(saved.sentContent.parts),
    '[PERSON_001]와 약 이야기를 했다.',
  );
  assert.equal(f.remote.wires.length, 1);
});

test('a review belongs to the original text, session and device registry revision', async (t) => {
  const { chat, mask, remote } = setup(t, async () => spans);
  const sid = await chat.create('first');
  const other = await chat.create('second');
  const original = await chat.prepare(sid, 'original', '합성민수');
  const plain = (text) => ({ parts: [{ kind: 'text', text }], items: [] });
  await assert.rejects(
    applyReview(chat, original, plain('다른 내용'), () => 'changed'),
    /invalid_review_source/,
  );
  await assert.rejects(
    chat.prepare(other, 'foreign', '합성민수', {
      reviewOf: 'original',
      reviewed: [],
    }),
    /invalid_review_source/,
  );
  await mask.register('user-a', 'PERSON', '다른 사람');
  await assert.rejects(
    applyReview(chat, original, plain('합성민수'), () => 'stale'),
    /stale_registry_prepare_new_request/,
  );
  assert.equal(remote.wires.length, 2);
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
  assert.equal(first.restored_text, '합성민수와 발표했군요.');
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
    (await chat.show(second)).turns[0].restored_reply,
    '합성민수와 발표했군요.',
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

test('AI diary generates, restores token offsets, protects edits, confirms and reopens', async (t) => {
  let available = true;
  const f = setup(t, async () => {
    if (!available) throw new Error('ner_model_missing');
    return [];
  });
  const sid = await f.chat.create('create');
  const second = await f.chat.create('second');
  await f.chat.prepare(sid, 'turn', '합성민수와 발표했다.', spans);
  await f.chat.finalizeAndSend(sid, 'turn');
  await assert.rejects(f.chat.diaryView(sid), /diary_draft_not_found/);
  assert.deepEqual(await f.chat.diarySessions(), []);

  const excerpt = await f.chat.diaryDraft(sid, 'excerpt');
  assert.equal(excerpt.generation_mode, 'user_excerpt');
  const draft = await f.chat.diaryGenerate(sid, 'generate', ['turn']);
  assert.equal(draft.generation_mode, 'ai_diary');
  assert.equal(
    draft.masked_text,
    '📓[PERSON_001]으로부터 소식을 들었다. [PERSON_001]도 안심했다.',
  );
  assert.equal(
    draft.restored_text,
    '📓합성민수로부터 소식을 들었다. 합성민수도 안심했다.',
  );
  assert.equal(f.remote.wires.at(-1).expected_revision, 1);
  assert.deepEqual(f.remote.wires.at(-1).source_request_ids, ['turn']);
  assert.equal(draft.restored_spans[0].start, '📓'.length);
  assert.deepEqual(
    draft.restored_spans.map(({ start, end }) =>
      draft.restored_text.slice(start, end),
    ),
    ['합성민수', '합성민수'],
  );

  const rawEdit = '연습 자료를 demo@example.test로 보냈다.';
  available = false;
  const beforeEdit = f.remote.wires.length;
  await assert.rejects(
    f.chat.protectDiaryEdit(
      sid,
      draft.draft_id,
      draft.draft_revision,
      'blocked-edit',
      rawEdit,
    ),
    /ner_model_missing/,
  );
  assert.equal(f.remote.wires.length, beforeEdit);
  available = true;
  const edited = await f.chat.protectDiaryEdit(
    sid,
    draft.draft_id,
    draft.draft_revision,
    'edit',
    rawEdit,
  );
  assert.equal(edited.restored_text, rawEdit);
  assert.equal(edited.generation_mode, 'ai_diary');
  assert.match(f.remote.wires.at(-1).message.masked_text, /\[EMAIL_001\]/);
  assert.ok(!JSON.stringify(f.remote.wires).includes('demo@example.test'));
  await assert.rejects(
    f.chat.diaryEdit(second, draft.draft_id, draft.draft_revision, 'edit'),
    /conversation_request_mismatch/,
  );

  const saved = await f.chat.diaryConfirm(
    sid,
    edited.draft_id,
    edited.draft_revision,
    'save',
    edited.source_request_ids,
  );
  const { chat } = f.reopen();
  assert.equal(saved.status, 'confirmed');
  assert.deepEqual(await chat.diaryView(sid), saved);
  const sessions = await chat.diarySessions();
  assert.equal(sessions.length, 1);
  assert.equal(sessions[0].sessionId, sid);
  assert.ok(!Number.isNaN(Date.parse(sessions[0].createdAt)));
});

test('archive edits mask both fields and restore originals only for the local registry', async (t) => {
  const f = setup(t, async () => []);
  const sid = await f.chat.create('create');
  const registry = f.remote.wires[0].registry_id;
  const rawTitle = '연락처 title@example.test';
  const rawBody = 'body@example.test에 자료를 보냈다.';
  const title = await f.chat.maskArchivedDiaryField(
    sid,
    registry,
    'archive-title',
    rawTitle,
  );
  const body = await f.chat.maskArchivedDiaryField(
    sid,
    registry,
    'archive-body',
    rawBody,
  );
  assert.equal(title.masked_text, '연락처 [EMAIL_001]');
  assert.equal(body.masked_text, '[EMAIL_002]에 자료를 보냈다.');
  assert.equal(f.remote.wires.length, 1);

  const { chat } = f.reopen();
  const allowed = [...title.entity_refs, ...body.entity_refs];
  const restore = (registryId, refs) =>
    chat.restoreArchivedDiary(
      sid,
      registryId,
      undefined,
      body.masked_text,
      title.masked_text,
      refs,
    );
  assert.equal(await restore(randomUUID(), allowed), undefined);
  await assert.rejects(
    restore(registry, body.entity_refs),
    /invalid_conversation_refs/,
  );
  const restored = await restore(registry, allowed);
  assert.equal(restored.complete, true);
  assert.equal(restored.title, rawTitle);
  assert.equal(restored.body, rawBody);
  assert.equal(restored.restored.length, 1);
  const { start, end } = restored.restored[0];
  assert.equal(restored.body.slice(start, end), 'body@example.test');
});

test('archive restores known names without changing memory bindings for an incomplete record', async (t) => {
  const f = setup(t);
  const sid = await f.chat.create('create');
  const registry = f.remote.wires[0].registry_id;
  await f.chat.prepare(sid, 'turn', '합성민수와 발표했다.', spans);
  await f.chat.finalizeAndSend(sid, 'turn');
  const draft = await f.chat.diaryGenerate(sid, 'generate');
  const confirmed = await f.chat.diaryConfirm(
    sid,
    draft.draft_id,
    draft.draft_revision,
    'confirm',
    draft.source_request_ids,
  );
  await f.chat.closeDiarySession(
    sid,
    confirmed.entry_id,
    confirmed.source_revision,
  );
  const known = await f.mask.register('user-a', 'PERSON', '합성나래');
  assert.equal(known.token, '[PERSON_002]');

  const { chat, mask } = f.reopen();
  const body = '🎵[PERSON_003]에게 얘기를 듣고 [PERSON_002]와 연습했다.';
  const title = '[PERSON_002]의 기록과 [PERSON_004]';
  const knownRef = { type: 'PERSON', token: known.token };
  const refs = [
    knownRef,
    { type: 'PERSON', token: '[PERSON_003]' },
    { type: 'PERSON', token: '[PERSON_004]' },
  ];
  const bindings = async () =>
    (await f.read()).state.conversation.servers['https://conversation.example']
      .sessions[sid].confirmedDiary.bindings;
  const before = await bindings();
  assert.deepEqual(Object.keys(before), ['[PERSON_001]']);
  assert.equal(
    await chat.restoreArchivedDiary(
      'unlinked-session',
      registry,
      confirmed.entry_id,
      body,
      title,
      refs,
    ),
    undefined,
  );
  const partial = await chat.restoreArchivedDiary(
    sid,
    registry,
    confirmed.entry_id,
    body,
    title,
    refs,
  );
  assert.equal(partial.complete, false);
  assert.equal(
    partial.body,
    '🎵[PERSON_003]에게 얘기를 듣고 합성나래와 연습했다.',
  );
  assert.equal(partial.title, '합성나래의 기록과 [PERSON_004]');
  assert.equal(partial.restored.length, 1);
  const { start, end } = partial.restored[0];
  assert.equal(partial.body.slice(start, end), '합성나래');
  assert.deepEqual(await bindings(), before);

  const full = await chat.restoreArchivedDiary(
    sid,
    registry,
    confirmed.entry_id,
    '[PERSON_002]과 연습했다.',
    '[PERSON_002]은요',
    [knownRef],
  );
  assert.equal(full.complete, true);
  assert.equal(full.title, '합성나래는요');
  assert.equal(full.body, '합성나래와 연습했다.');
  assert.deepEqual(Object.keys(await bindings()), ['[PERSON_002]']);

  const titleOnly = await mask.register('user-a', 'PERSON', '합성두리');
  const owner = {
    account: 'user-a',
    authority: 'https://account.test',
    server: 'https://conversation.example',
  };
  await chat.restoreArchivedDiary(
    sid,
    registry,
    confirmed.entry_id,
    '연습했다.',
    titleOnly.token + '의 일기',
    [{ type: 'PERSON', token: titleOnly.token }],
  );
  assert.deepEqual(await bindings(), {});
  const backup = JSON.parse(exportNames((await f.read()).state, owner));
  assert.equal(
    backup.entries.find((row) => row.sessionId === sid).names[titleOnly.token],
    '합성두리',
  );
});

test('an AI generation request refuses an extractive or unknown result', async (t) => {
  const f = setup(t);
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 발표했다.', spans);
  await f.chat.finalizeAndSend(sid, 'turn');
  const request = f.remote.request;
  for (const mode of ['user_excerpt', 'unknown']) {
    f.remote.request = async (...args) => ({
      ...(await request(...args)),
      generation_mode: mode,
    });
    await assert.rejects(
      f.chat.diaryGenerate(sid, 'generate'),
      /invalid_conversation_response/,
    );
  }
});

test('confirmed diary reopens and retries the exact close after an interrupted response', async (t) => {
  const f = setup(t, async () => [
    { type: 'ORGANIZATION', surface: '단풍공방', start: 0, end: 4 },
  ]);
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 발표했다.', spans);
  await f.chat.finalizeAndSend(sid, 'turn');
  const draft = await f.chat.diaryGenerate(sid, 'generate');
  const edited = await f.chat.protectDiaryEdit(
    sid,
    draft.draft_id,
    draft.draft_revision,
    'edit',
    '단풍공방에서 발표 연습을 했다.',
  );
  const saved = await f.chat.diaryConfirm(
    sid,
    edited.draft_id,
    edited.draft_revision,
    'save',
    edited.source_request_ids,
  );

  const next = await f.chat.create('next');
  await f.chat.prepare(next, 'turn-next', '합성민수와 다시 만났다.', spans);
  await f.chat.finalizeAndSend(next, 'turn-next');
  assert.ok(
    !f.remote.wires
      .at(-1)
      .memory_entity_refs.some(({ token }) => token === '[ORG_001]'),
  );
  const checkState = await f.read();
  assert.equal(
    checkState.state.entities.find(({ token }) => token === '[ORG_001]').status,
    'provisional',
  );

  const request = f.remote.request;
  let dropClose = true;
  f.remote.request = async (...args) => {
    const response = await request(...args);
    if (dropClose && args[1].endsWith('/close')) {
      dropClose = false;
      throw new Error('connection_lost');
    }
    return response;
  };
  await assert.rejects(
    f.chat.closeDiarySession(sid, saved.entry_id, saved.source_revision),
    /connection_lost/,
  );
  assert.equal(f.remote.sessions.get(sid).status, 'closed');

  const { chat } = f.reopen();
  const reopenable = (await chat.diarySessions()).find(
    ({ sessionId }) => sessionId === sid,
  );
  assert.equal(reopenable.status, 'active');
  assert.deepEqual(await chat.diaryView(sid), saved);
  await chat.closeDiarySession(sid, saved.entry_id, saved.source_revision);
  assert.equal(
    (await chat.sessions()).find(({ session_id }) => session_id === sid).status,
    'closed',
  );
  const closes = f.remote.wires.filter(
    (body) =>
      body?.request_id === f.remote.sessions.get(sid).closeBody.request_id,
  );
  assert.equal(closes.length, 2);
  assert.deepEqual(closes[0], closes[1]);
  assert.equal(f.remote.wires.filter((body) => body?.confirmed).length, 1);
  assert.equal(
    f.remote.wires.filter((body) => body?.request_id === 'generate').length,
    1,
  );
  const wireCount = f.remote.wires.length;
  await chat.closeDiarySession(sid, saved.entry_id, saved.source_revision);
  assert.equal(f.remote.wires.length, wireCount);

  const later = await chat.create('later');
  await chat.prepare(later, 'turn-later', '합성민수와 발표를 했지?', spans);
  await chat.finalizeAndSend(later, 'turn-later');
  assert.ok(
    f.remote.wires
      .at(-1)
      .memory_entity_refs.some(({ token }) => token === '[ORG_001]'),
  );
  assert.ok(!JSON.stringify(f.remote.wires).includes('단풍공방'));
});

test('diary close does not use a saved diary for an outdated conversation revision', async (t) => {
  const f = setup(t);
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 발표했다.', spans);
  await f.chat.finalizeAndSend(sid, 'turn');
  const draft = await f.chat.diaryGenerate(sid, 'generate');
  const saved = await f.chat.diaryConfirm(
    sid,
    draft.draft_id,
    draft.draft_revision,
    'save',
    draft.source_request_ids,
  );
  await f.chat.prepare(sid, 'another', '합성민수와 다시 연습했다.', spans);
  await f.chat.finalizeAndSend(sid, 'another');
  const wireCount = f.remote.wires.length;
  await assert.rejects(
    f.chat.closeDiarySession(sid, saved.entry_id, saved.source_revision),
    /stale_diary_revision/,
  );
  assert.equal(f.remote.wires.length, wireCount);
  assert.equal((await f.chat.sessions())[0].status, 'active');
  assert.deepEqual(await f.chat.diaryView(sid), saved);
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

test('normal send and an explicitly consented retry stream the same reviewed turn and commit only the validated reply', async (t) => {
  const f = setup(t, async () => spans);
  const token = 'account-session-token';
  const posted = [];
  const paths = [];
  let mode = 'uncertain';
  const server = createServer(async (req, res) => {
    try {
      assert.equal(req.headers.authorization, 'Bearer ' + token);
      const bytes = [];
      for await (const chunk of req) bytes.push(chunk);
      const body = bytes.length
        ? JSON.parse(Buffer.concat(bytes).toString())
        : undefined;
      const path = req.url;
      paths.push(path);
      if (path.endsWith('/turns/stream')) {
        assert.equal(req.headers.accept, 'text/event-stream');
        posted.push(body);
        if (mode === 'rejected') {
          res.writeHead(413, { 'content-type': 'application/json' });
          res.end(JSON.stringify({ error: 'conversation_message_too_long' }));
          return;
        }
        if (mode === 'unsupported') {
          res.writeHead(501, { 'content-type': 'application/json' });
          res.end(JSON.stringify({ error: 'streaming_not_supported' }));
          return;
        }
        res.writeHead(200, { 'content-type': 'text/event-stream' });
        res.write('event: delta\ndata: {"text":"확인 중 ["}\n\n');
        if (mode === 'uncertain') {
          res.end(
            'event: error\ndata: {"error":"bedrock_outcome_unknown"}\n\n',
          );
          return;
        }
        res.write('event: reset\ndata: {}\n\n');
        const done = await f.remote.request(
          req.method,
          path.slice(0, -7),
          body,
        );
        res.end('event: done\ndata: ' + JSON.stringify(done) + '\n\n');
      } else {
        res.writeHead(200, { 'content-type': 'application/json' });
        res.end(JSON.stringify(await f.remote.request(req.method, path, body)));
      }
    } catch (cause) {
      res.destroy(cause);
    }
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const origin = 'http://127.0.0.1:' + server.address().port;
  const chat = new BackgroundConversation(
    f.storage,
    f.mask,
    'user-a',
    origin,
    randomUUID,
    conversationTransport(origin, token, fetch),
  );
  const sid = await chat.create('create');
  const initial = await chat.prepare(
    sid,
    'stream-turn',
    '합성민수와 발표했다.',
  );
  const turn = await applyReview(
    chat,
    initial,
    reviewFromSpans(initial.text, initial.spans).content,
    () => 'unused',
  );
  const reviewed = await finalizeReview(chat, turn, []);
  const shown = [];
  await assert.rejects(
    chat.finalizeAndSend(
      sid,
      reviewed.requestId,
      [],
      true,
      reviewed.sentContent,
      (text) => shown.push(text),
    ),
    /bedrock_outcome_unknown/,
  );
  assert.deepEqual(shown, ['확인 중 ', '']);
  const [pending] = await chat.deviceOutbox(sid);
  assert.equal(pending.response, undefined);
  assert.deepEqual(pending.review, reviewed.sentContent);
  mode = 'success';
  const result = await chat.send(
    sid,
    reviewed.requestId,
    true,
    3,
    undefined,
    (text) => shown.push(text),
  );
  assert.equal(result.restored_text, '합성민수와 발표했군요.');
  assert.deepEqual(
    posted.map((body) => [
      body.message.request_id,
      body.regenerate_after_attempt,
    ]),
    [
      ['stream-turn', undefined],
      ['stream-turn', 3],
    ],
  );
  assert.equal(JSON.stringify(posted).includes('합성민수'), false);
  assert.deepEqual(shown, ['확인 중 ', '', '확인 중 ', '']);
  assert.equal(
    paths.some((path) => path.endsWith('/turns')),
    false,
  );
  assert.equal(
    (await chat.deviceOutbox(sid))[0].response.masked_reply,
    result.masked_reply,
  );
  mode = 'rejected';
  await chat.prepare(sid, 'another', '합성민수와 쉬었다.');
  await assert.rejects(
    chat.finalizeAndSend(sid, 'another', [], true, undefined, () => {}),
    /conversation_message_too_long/,
  );
  await chat.discardRejected(sid, 'another');
  mode = 'unsupported';
  await chat.prepare(sid, 'fallback', '합성민수와 쉬었다.');
  const fallback = await chat.finalizeAndSend(
    sid,
    'fallback',
    [],
    true,
    undefined,
    () => assert.fail('non-stream fallback has no preview'),
  );
  assert.equal(fallback.revision, 2);
  assert.equal(paths.filter((path) => path.endsWith('/turns')).length, 1);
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

test('switching style keeps the greeting, conversation, turns and original creation request', async (t) => {
  const f = setup(t, async () => spans);
  const sid = await f.chat.create('start', 'listening');
  await f.chat.prepare(sid, 'first', '합성민수와 발표했어요.', spans);
  await f.chat.finalizeAndSend(sid, 'first');
  await f.chat.changeStyle(sid, 'comforting');
  const { chat } = f.reopen();
  const card = sessionCard((await chat.deviceSessions())[0]);
  assert.equal(card.initialStyle, 'listening');
  assert.equal(card.style, 'comforting');
  assert.deepEqual(
    (await loadDeviceHistory(chat, sid)).messages.map((m) => m.id),
    ['first', 'first-reply'],
  );
  assert.deepEqual(
    (await chat.sessions()).map((s) => [s.session_id, s.revision]),
    [[sid, 1]],
  );
  assert.equal(await chat.create('start', 'listening'), sid);
  await assert.rejects(
    chat.create('start', 'comforting'),
    /request_id_conflict/,
  );
  await chat.changeStyle(sid, 'guided');
  const change = f.remote.wires.at(-1);
  assert.equal(change.expected_style, 'comforting');
  assert.equal(change.expected_revision, 1);
  await chat.close(sid, 'done');
  await assert.rejects(
    chat.changeStyle(sid, 'comforting'),
    /conversation_closed/,
  );
});

test('a lost style reply is recovered with the same request after restarting the phone', async (t) => {
  const f = setup(t, async () => spans);
  const sid = await f.chat.create('start');
  const wire = f.remote.request;
  let first;
  f.remote.request = async (method, path, body) => {
    const reply = await wire(method, path, body);
    if (path.endsWith('/style')) {
      first = structuredClone(body);
      throw Error('connection_lost');
    }
    return reply;
  };
  await assert.rejects(f.chat.changeStyle(sid, 'listening'), /connection_lost/);
  assert.equal((await f.chat.deviceSessions())[0].style, 'guided');
  await assert.rejects(f.chat.resumeClose(sid), /local_style_pending/);
  await f.chat.prepare(sid, 'next', '합성민수와 발표했어요.', spans);
  await assert.rejects(
    f.chat.finalizeAndSend(sid, 'next'),
    /local_style_pending/,
  );
  const { chat } = f.reopen();
  f.remote.request = wire;
  const history = await loadDeviceHistory(chat, sid);
  assert.equal(history.style, 'listening');
  assert.deepEqual(
    f.remote.wires.filter((b) => b?.expected_style),
    [first, first],
  );
  assert.equal((await chat.deviceSessions())[0].initialStyle, 'guided');
  await chat.finalizeAndSend(sid, 'next');
});

test('stale style choices can be refreshed from history and unsupported servers leave sending available', async (t) => {
  const f = setup(t, async () => spans);
  const sid = await f.chat.create('start');
  const session = f.remote.sessions.get(sid);
  session.style = 'comforting';
  await assert.rejects(
    f.chat.changeStyle(sid, 'listening'),
    /stale_conversation_style/,
  );
  assert.equal((await loadDeviceHistory(f.chat, sid)).style, 'comforting');
  assert.equal((await f.chat.deviceSessions())[0].initialStyle, 'guided');
  const wire = f.remote.request;
  f.remote.request = async (method, path, body) => {
    if (method === 'PATCH') throw Error('http_status_405');
    const response = await wire(method, path, body);
    if (method === 'GET') delete response.style;
    return response;
  };
  await assert.rejects(f.chat.changeStyle(sid, 'guided'), /http_status_405/);
  assert.equal((await loadDeviceHistory(f.chat, sid)).style, 'comforting');
  await f.chat.prepare(sid, 'next', '합성민수와 발표했어요.', spans);
  await f.chat.finalizeAndSend(sid, 'next');
});

test('보호 설정이 전송 직전에 변경되면 일기 편집과 기억 정정은 HTTP 요청을 보내지 않는다', async (t) => {
  const f = setup(t, async () => []);
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 발표했다.', spans);
  await f.chat.finalizeAndSend(sid, 'turn');
  const draft = await f.chat.diaryGenerate(sid, 'generate');
  const before = f.remote.wires.length;
  const rejectChangedPolicy = () => {
    throw Error('privacy_settings_changed');
  };
  await assert.rejects(
    f.chat.protectDiaryEdit(
      sid,
      draft.draft_id,
      draft.draft_revision,
      'edit-1',
      '바꾼 문장',
      rejectChangedPolicy,
    ),
    /privacy_settings_changed/,
  );
  await assert.rejects(
    f.chat.correctMemory(
      sid,
      'turn',
      'amend-1',
      1,
      '정정한 문장',
      rejectChangedPolicy,
    ),
    /privacy_settings_changed/,
  );
  assert.equal(f.remote.wires.length, before);
});

test('일기 최종 가림과 실제 전송 사이의 설정 변경은 보류하고 발송 후 응답 유실은 동일 승인으로 복구한다', async (t) => {
  const f = setup(
    t,
    async () => [],
    {},
    createLocalGeneralizer({
      identity: 'edit-retry',
      threshold: assets.threshold,
      classify: async () => ({ score: 1, truncated: false }),
      clean: async (text) => text.replace('우울증 약', '약'),
    }),
  );
  const sid = await f.chat.create('create');
  await f.chat.prepare(sid, 'turn', '합성민수와 발표했다.', spans);
  await f.chat.finalizeAndSend(sid, 'turn');
  const draft = await f.chat.diaryGenerate(sid, 'generate');
  let enabled = false;
  const review = async (id) => {
    const snapshot = enabled;
    const assertCurrent = () => {
      if (enabled !== snapshot) throw Error('privacy_settings_changed');
    };
    return {
      reviewedEdit: {
        ...(await reviewDiaryEdit(
          f.chat,
          sid,
          id,
          '우울증 약을 먹었다.',
          async (content) => content,
          () => assert.fail('unexpected name'),
          () => id + '-review',
          snapshot ? f.chat.generalizeTurn.bind(f.chat) : undefined,
          assertCurrent,
        )),
        assertCurrent,
      },
    };
  };
  const submit = (attempt) =>
    f.chat.diaryEdit(
      sid,
      draft.draft_id,
      draft.draft_revision,
      attempt.reviewedEdit.requestId,
      () => startDiaryEditDispatch(attempt),
      attempt.reviewedEdit.sentContent,
    );
  const old = await review('old-edit');
  const before = f.remote.wires.length;
  enabled = true;
  await assert.rejects(submit(old), /privacy_settings_changed/);
  assert.equal(f.remote.wires.length, before);
  assert.equal(old.dispatched, undefined);
  const approved = await review('new-edit');
  const posted = [];
  const remote = f.remote.request;
  let committed;
  f.remote.request = async (method, path, body) => {
    if (method !== 'PATCH') return remote(method, path, body);
    posted.push(JSON.stringify(body));
    if (committed) return committed;
    committed = await remote(method, path, body);
    throw Error('response_lost');
  };
  await assert.rejects(submit(approved), /response_lost/);
  assert.equal(approved.dispatched, true);
  assert.equal(JSON.parse(posted[0]).message.masked_text, '약을 먹었다.');
  enabled = false;
  await submit(approved);
  assert.equal(posted.length, 2);
  assert.equal(posted[0], posted[1]);
});
