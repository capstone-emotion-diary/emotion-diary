import assert from 'node:assert/strict';
import test from 'node:test';
import { maskSelection } from '../src/conversation/review.ts';

test('수동 가리기는 지정한 구간만 바꾸고 이모지·공백·줄바꿈을 보존한다', () => {
  const text = '🙂 수정  수정\n';
  const source = [
    { kind: 'text', text },
    { kind: 'text', text: '수정' },
  ];
  const start = text.lastIndexOf('수정');
  const result = maskSelection(
    source,
    { partIndex: 0, start, end: start + 2 },
    { type: 'PERSON' },
    'selected',
  );
  assert.deepEqual(result, [
    { kind: 'text', text: '🙂 수정  ' },
    {
      kind: 'mask',
      id: 'selected',
      type: 'PERSON',
      original: '수정',
      label: '사람',
      sent: '사람',
    },
    { kind: 'text', text: '\n' },
    source[1],
  ]);
  assert.equal(source[0].text, text);
});
