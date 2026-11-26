import assert from 'node:assert/strict';
import test from 'node:test';

import { errorView } from '../src/conversation/errors.ts';
import { quoted, sameChoice } from '../src/conversation/sendCheck.ts';

test('오류 코드를 화면 종류로 나눈다', () => {
  assert.equal(errorView('unmasked_contact').kind, 'blocked');
  assert.equal(errorView('http_status_503').kind, 'retrying');
  assert.equal(errorView('bedrock_outcome_unknown').kind, 'retrying');
  assert.equal(errorView('generated_token_not_allowed').kind, 'hidden_reply');
  assert.equal(errorView('invalid_conversation_refs').kind, 'hidden_reply');
  assert.equal(errorView('something_new').kind, 'failed');
});

test('오류 문구에 코드·토큰을 넣지 않는다', () => {
  for (const code of [
    'unmasked_contact',
    'http_status_500',
    'generated_token_not_allowed',
    'conversation_closed',
    'unknown_code',
  ]) {
    const view = errorView(code);
    const text = JSON.stringify(view);
    assert.doesNotMatch(text, /\[(PERSON|ORG|PHONE|EMAIL)_/);
    assert.ok(!text.includes(code));
  }
});

test('따옴표 뒤 조사를 받침에 맞춘다', () => {
  assert.equal(quoted('수정이', '은', '는'), '‘수정이’는');
  assert.equal(quoted('보람', '을', '를'), '‘보람’을');
});

test('같은 선택인지 비교한다', () => {
  const a = { kind: 'existing', entityId: 'x' };
  assert.ok(sameChoice(a, { kind: 'existing', entityId: 'x' }));
  assert.ok(!sameChoice(a, { kind: 'existing', entityId: 'y' }));
  assert.ok(!sameChoice(undefined, { kind: 'new' }));
  assert.ok(sameChoice({ kind: 'new' }, { kind: 'new' }));
});
