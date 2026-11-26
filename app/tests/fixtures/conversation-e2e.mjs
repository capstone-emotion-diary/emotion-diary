// Invoked by Python integration tests against the real FastAPI/SQLite server.
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { storage, pipeline } from '../support/background.mjs';
import {
  BackgroundConversation,
  conversationTransport,
} from '../../modules/local-identity/conversation.ts';
const [server, path] = process.argv.slice(2);
let opened = storage(path);
function client() {
  const mask = pipeline(opened.storage);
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
  await chat.closeDiarySession(
    sid,
    confirmed.entry_id,
    confirmed.source_revision,
  );
  opened.db.close();
  opened = storage(path);
  chat = client();
  assert.equal((await chat.diarySessions())[0].status, 'closed');
  assert.deepEqual(await chat.diaryView(sid), confirmed);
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
