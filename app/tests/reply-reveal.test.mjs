import assert from 'node:assert/strict';
import test from 'node:test';

import {
  createReplyReveal,
  revealedReplyEnd,
} from '../src/conversation/replyReveal.ts';

test('each revealed step ends on a complete Hangul or emoji grapheme', () => {
  const parts = ['각', '한', '👩🏽‍💻', '🇰🇷', 'e\u0301'];
  const reply = parts.join('');
  const plan = createReplyReveal(reply);
  for (let index = 0; index < parts.length; index++) {
    assert.equal(
      reply.slice(0, revealedReplyEnd(plan, index * 24)),
      parts.slice(0, index + 1).join(''),
    );
  }
});

test('a late frame reveals the complete reply and long reveals are capped', () => {
  assert.equal(createReplyReveal('👨‍👩‍👧‍👦'), undefined);
  const reply = '오늘 하루 어땠어요? '.repeat(100);
  const plan = createReplyReveal(reply);
  assert.equal(plan.duration, 2200);
  assert.equal(revealedReplyEnd(plan, -1), 1);
  assert.equal(revealedReplyEnd(plan, plan.duration), reply.length);
  assert.equal(revealedReplyEnd(plan, 8000), reply.length);
});
