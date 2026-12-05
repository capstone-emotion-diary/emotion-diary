// Invoked by Python integration tests against the real FastAPI/SQLite server.
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { storage, pipeline } from '../support/background.mjs';
import { identifySamePeople } from '../../modules/local-identity/person-memory.ts';
import {
  BackgroundConversation,
  conversationTransport,
} from '../../modules/local-identity/conversation.ts';
const [server, path] = process.argv.slice(2);
let opened = storage(path);
function client(mask = pipeline(opened.storage)) {
  return new BackgroundConversation(
    opened.storage,
    mask,
    'user-a',
    server,
    randomUUID,
    conversationTransport(server, 'synthetic-integration-token'),
  );
}
let chat = client();
const span = [{ type: 'PERSON', surface: '합성민수', start: 0, end: 4 }];
try {
  const sid = await chat.create('source-session');
  await chat.prepare(
    sid,
    'source-turn',
    '합성민수와 발표 연습을 했고 질문은 두 개였다.',
    span,
  );
  await chat.finalizeAndSend(sid, 'source-turn');
  let draft = await chat.diaryDraft(sid, 'draft');
  assert.ok(draft.restored_text.includes('두 개'));
  await chat.prepare(
    sid,
    'edit',
    '합성민수와 발표 연습을 했고 질문은 세 개였다.',
    span,
  );
  await pipeline(opened.storage).finalize('user-a', 'edit');
  draft = await chat.diaryEdit(
    sid,
    draft.draft_id,
    draft.draft_revision,
    'edit',
  );
  const confirmed = await chat.diaryConfirm(
    sid,
    draft.draft_id,
    draft.draft_revision,
    'confirm',
    draft.source_request_ids,
  );
  assert.equal(confirmed.status, 'confirmed');
  assert.ok(confirmed.restored_text.includes('세 개'));
  await chat.close(sid, 'close');
  opened.db.close();
  opened = storage(path);
  chat = client();
  const current = await chat.create('current-session');
  await chat.prepare(
    current,
    'recall',
    '합성민수와 발표 연습했던 거 기억나?',
    span,
  );
  const answer = await chat.finalizeAndSend(current, 'recall');
  assert.equal(answer.memory.status, 'provided');
  assert.equal(answer.memory.sources[0].request_id, confirmed.entry_id);
  assert.ok(answer.restored_text.includes('세 개'));
  assert.equal(
    (await chat.show(current)).turns[0].restored_user,
    '합성민수와 발표 연습했던 거 기억나?',
  );
  await chat.excludeMemory(sid);
  await assert.rejects(
    chat.send(current, 'recall'),
    /conversation_memory_changed/,
  );
  const fresh = await chat.create('after-exclusion');
  await chat.prepare(
    fresh,
    'no-memory',
    '합성민수와 발표 연습했던 거 기억나?',
    span,
  );
  const noMemory = await chat.finalizeAndSend(fresh, 'no-memory');
  assert.equal(noMemory.memory.status, 'empty');
  // Two earlier conversations have different people until the writer explicitly links them.
  const name = '합성지우';
  const linkedClient = () =>
    client(
      pipeline(
        opened.storage,
        async (text) =>
          [...text.matchAll(/합성지우/gu)].map((match) => ({
            type: 'PERSON',
            surface: name,
            start: match.index,
            end: match.index + name.length,
          })),
        {
          decide: async ({ mentions }) =>
            mentions.map((m) => ({
              mentionId: m.mention_id,
              action: 'new',
              newGroup: m.mention_id,
              canonical: m.surface,
              evidence: m.surface,
            })),
          identifySamePeople: (bundle, historical) =>
            identifySamePeople(bundle, async () => 'YES', historical),
        },
      ),
    );
  chat = linkedClient();
  const tokens = [];
  for (const [id, text] of [
    ['work', '회사 동료 합성지우에게 발표 자료를 인수인계받았다.'],
    ['meal', '합성지우와 밥을 먹으며 발표 자료를 읽었다.'],
  ]) {
    const source = await chat.create(id + '-session');
    await chat.prepareTurn(source, id, text);
    await chat.finalizeAndSend(source, id);
    tokens.push(
      (await chat.deviceOutbox(source))[0].finalized.payload.entity_refs[0]
        .token,
    );
    await chat.close(source, id + '-close');
  }
  assert.notEqual(tokens[0], tokens[1]);
  const linked = await chat.create('link-session');
  const claim = '밥 먹은 합성지우가 인수인계해 준 회사 동료 합성지우야.';
  const prepared = await chat.prepareTurn(linked, 'link', claim);
  assert.equal(prepared.personLinks.length, 1);
  await chat.finalizeAndSend(linked, 'link');
  opened.db.close();
  opened = storage(path);
  chat = linkedClient();
  await chat.prepareTurn(
    linked,
    'linked-recall',
    '발표 자료에 대해 무슨 일이 있었는지 기억나?',
  );
  const recalled = await chat.finalizeAndSend(linked, 'linked-recall');
  assert.deepEqual(recalled.memory.sources.map((s) => s.request_id).sort(), [
    'meal',
    'work',
  ]);
  assert.ok(recalled.restored_text.includes(name));
  console.log(
    JSON.stringify({
      status: 'passed',
      sourceSession: sid,
      currentSession: current,
      entryId: confirmed.entry_id,
    }),
  );
} finally {
  opened.db.close();
}
