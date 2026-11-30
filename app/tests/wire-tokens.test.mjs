import assert from 'node:assert/strict';
import test from 'node:test';

import { prepareSendReview } from '../src/conversation/prepareSendReview.ts';
import { assignWireTokens, wireText } from '../src/conversation/wireTokens.ts';

// 합성 데이터만 쓴다.
const person = (id, original) => ({
  kind: 'mask',
  id,
  type: 'PERSON',
  label: '사람',
  sent: '사람',
  original,
});
const text = (value) => ({ kind: 'text', text: value });

test('연락처는 서버 계약과 같은 토큰으로 나간다', async () => {
  const { content } = await prepareSendReview(
    '🙂 010-1234-5678 / me@example.test',
  );
  const sent = assignWireTokens(content, []);
  assert.equal(wireText(sent.parts), '🙂 [PHONE_001] / [EMAIL_001]');
});

test('같은 대화에서 같은 원문은 같은 토큰, 새 원문은 다음 번호를 받는다', () => {
  const first = assignWireTokens(
    {
      parts: [person('a', '가온'), text('와 '), person('b', '나래')],
      items: [],
    },
    [],
  );
  assert.equal(wireText(first.parts), '[PERSON_001]와 [PERSON_002]');

  const second = assignWireTokens(
    {
      parts: [person('c', '나래'), text('랑 '), person('d', '다솜')],
      items: [],
    },
    [first],
  );
  assert.equal(wireText(second.parts), '[PERSON_002]랑 [PERSON_003]');
});

test('주소·민감정보는 토큰 없이 바꾼 표현 그대로 둔다', () => {
  const sent = assignWireTokens(
    {
      parts: [
        {
          kind: 'mask',
          id: 'h',
          type: 'SENSITIVE',
          label: '건강 문제',
          sent: '건강 문제',
          original: '감기',
        },
        text('로 쉬었다'),
      ],
      items: [],
    },
    [],
  );
  assert.equal(wireText(sent.parts), '건강 문제로 쉬었다');
});

test('원문은 전송 문장에 들어가지 않는다', () => {
  const sent = assignWireTokens(
    { parts: [person('a', '가온'), text(' 만남')], items: [] },
    [],
  );
  assert.ok(!wireText(sent.parts).includes('가온'));
});
