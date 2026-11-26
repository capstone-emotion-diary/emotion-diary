import assert from 'node:assert/strict';
import test from 'node:test';

import { restoredNotice, splitRestored } from '../src/diary/types.ts';

test('되살린 부분과 나머지로 본문을 나눈다', () => {
  const body = '어제 A를 만났다. B에서.';
  const parts = splitRestored(body, [
    { start: 11, end: 12, type: 'ADDRESS', sentAs: '주소 A' },
    { start: 3, end: 4, type: 'PERSON', sentAs: '사람 A' },
  ]);
  assert.deepEqual(
    parts.map((p) => [p.text, p.span?.sentAs]),
    [
      ['어제 ', undefined],
      ['A', '사람 A'],
      ['를 만났다. ', undefined],
      ['B', '주소 A'],
      ['에서.', undefined],
    ],
  );
});

test('겹치거나 범위를 벗어난 밑줄은 버린다', () => {
  const parts = splitRestored('가나다', [
    { start: 0, end: 2, type: 'PERSON', sentAs: 'x' },
    { start: 1, end: 3, type: 'PERSON', sentAs: 'y' },
    { start: 2, end: 9, type: 'PERSON', sentAs: 'z' },
  ]);
  assert.deepEqual(
    parts.map((p) => p.text),
    ['가나', '다'],
  );
});

test('안내 문구의 조사를 마지막 표현에 맞춘다', () => {
  const span = (sentAs) => ({ start: 0, end: 1, type: 'SENSITIVE', sentAs });
  assert.match(
    restoredNotice([span('건강 문제'), span('주소 A')]),
    /^밑줄 친 말은 서버에 "건강 문제", "주소 A"로 갔고/,
  );
  assert.match(restoredNotice([span('종교 활동')]), /"종교 활동"으로 갔고/);
  assert.equal(
    restoredNotice([]),
    '확정한 일기는 다음 대화에서 기억으로 쓰여요.',
  );
});
