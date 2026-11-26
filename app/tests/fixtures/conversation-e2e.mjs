// Invoked by Python integration tests against the real FastAPI/SQLite server.
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { storage, pipeline } from '../support/background.mjs';
import { testGeneralizer } from '../support/generalization.mjs';
import { createLocalGeneralizer } from '../../modules/local-identity/generalization.ts';
import {
  BackgroundConversation,
  conversationTransport,
} from '../../modules/local-identity/conversation.ts';
const [server, path] = process.argv.slice(2);
let opened = storage(path);
function client(generalizer = testGeneralizer) {
  const mask = pipeline(opened.storage, async () => []);
  return new BackgroundConversation(
    opened.storage,
    mask,
    'user-a',
    server,
    randomUUID,
    conversationTransport(server, 'synthetic-integration-token'),
    generalizer,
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
  const upgraded = client({ ...testGeneralizer, identity: 'scripted-v2' });
  assert.equal((await upgraded.show(sid)).turns.length, 1);
  assert.equal(
    (await upgraded.diaryView(sid)).restored_text,
    confirmed.restored_text,
  );
  await upgraded.excludeMemory(sid);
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
  // The real test server caps turns at 128 code points, below the client's default.
  const limitClient = client({
    ...testGeneralizer,
    async protect(message) {
      return message.masked_text === '짧은 입력'
        ? { ...message, masked_text: '긴 문장 '.repeat(40).trim() }
        : message;
    },
  });
  const limitSid = await limitClient.create('narrow-server');
  await limitClient.prepare(limitSid, 'expanded', '짧은 입력', []);
  await assert.rejects(
    limitClient.finalizeAndSend(limitSid, 'expanded'),
    /conversation_message_too_long/,
  );
  await limitClient.prepare(limitSid, 'replacement', '책을 읽었다.', []);
  const replacement = await limitClient.finalizeAndSend(
    limitSid,
    'replacement',
  );
  assert.equal(replacement.revision, 1);
  await limitClient.close(limitSid, 'finished');
  // A dropped phone token must not leave stale refs that the real API rejects.
  const tokenClient = client(
    createLocalGeneralizer({
      identity: 'http-token-forward',
      classify: async () => ({ score: 1, truncated: false }),
      clean: async (text) => text.replace('[PHONE_001]', '연락처'),
    }),
  );
  const tokenSid = await tokenClient.create('token-forward');
  await tokenClient.prepare(
    tokenSid,
    'drop-phone',
    '합성민수의 연락처는 010-0000-0000이다.',
    span,
  );
  const tokenResult = await tokenClient.finalizeAndSend(tokenSid, 'drop-phone');
  assert.equal(tokenResult.revision, 1);
  assert.equal(
    (await tokenClient.show(tokenSid)).turns[0].user.masked_text.includes(
      '[PHONE_001]',
    ),
    false,
  );
  const outputText =
    '[PERSON_001]은 합성민수, 가상공방, 010-0000-1234, new@example.com을 이야기했다.';
  const contactClient = client(
    createLocalGeneralizer({
      identity: 'http-output-forward',
      classify: async () => ({ score: 1, truncated: false }),
      clean: async () => outputText,
    }),
  );
  const contactSid = await contactClient.create('output-forward');
  await contactClient.prepare(
    contactSid,
    'generated-contact',
    '합성민수와 이야기했다.',
    span,
  );
  assert.equal(
    (await contactClient.finalizeAndSend(contactSid, 'generated-contact'))
      .revision,
    1,
  );
  assert.equal(
    (await contactClient.show(contactSid)).turns[0].user.masked_text,
    outputText,
  );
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
