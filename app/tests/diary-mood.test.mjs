import assert from 'node:assert/strict';
import test from 'node:test';
import { isMood, monthSummary } from '../src/diary/mood.ts';

test('monthly self-reports exclude empty and other-month diaries and count each entry once', () => {
  const day = (month, mood) => ({ date: new Date(2026, month, 4), mood });
  const entries = [
    day(11, null),
    day(11, { score: 4, label: '기쁨' }),
    day(11, { score: 2, label: '지침' }),
    day(10, { score: 1, label: '불안' }),
  ];
  assert.deepEqual(monthSummary(entries, 2026, 11), {
    count: 2,
    average: 3,
    counts: [
      { label: '기쁨', count: 1 },
      { label: '지침', count: 1 },
    ],
  });
  assert.deepEqual(monthSummary(entries, 2025, 11), {
    count: 0,
    average: null,
    counts: [],
  });
  assert.equal(isMood({ score: 5, label: '평온' }), true);
  for (const value of [
    null,
    { score: 0, label: '기쁨' },
    { score: 5, label: '기타' },
    { score: 2.5, label: '불안' },
  ])
    assert.equal(isMood(value), false);
});
