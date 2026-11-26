import assert from 'node:assert/strict';
import test from 'node:test';

import { linkQuestion, maskLabel } from '../src/people/labels.ts';

test('토큰 번호를 가림 표시 글자로 바꾼다', () => {
  assert.equal(maskLabel('PERSON', '[PERSON_001]'), '사람 A');
  assert.equal(maskLabel('PERSON', '[PERSON_026]'), '사람 Z');
  assert.equal(maskLabel('PERSON', '[PERSON_027]'), '사람 AA');
  assert.equal(maskLabel('ORGANIZATION', '[ORG_002]'), '기관 B');
  assert.equal(maskLabel('PHONE', '[PHONE_001]'), '전화 A');
  assert.equal(maskLabel('EMAIL', 'invalid'), '이메일');
});

const entity = (name, aliases) => ({
  id: 'x',
  type: 'PERSON',
  name,
  token: '[PERSON_001]',
  status: 'provisional',
  aliases,
});

test('자동 판단 문구의 조사를 받침에 맞춘다', () => {
  assert.equal(
    linkQuestion(entity('이서연', ['서연'])),
    '‘서연’과 ‘이서연’을 같은 사람으로 이었어요. 맞나요?',
  );
  assert.equal(
    linkQuestion(entity('김수지', ['수지'])),
    '‘수지’와 ‘김수지’를 같은 사람으로 이었어요. 맞나요?',
  );
  assert.equal(
    linkQuestion(entity('이서연', [])),
    '‘이서연’을 새 사람으로 저장했어요. 맞나요?',
  );
});
