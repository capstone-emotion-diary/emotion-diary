import assert from 'node:assert/strict';
import test from 'node:test';
import { receiptParts } from '../src/conversation/receiptParts.ts';

const text = (value) => ({ kind: 'text', text: value });
const mask = {
  kind: 'mask',
  id: 'm1',
  label: '사람',
  type: 'PERSON',
  sent: '[PERSON_001]',
  original: '박서진',
};

test('지난 전송 기록에서 추상화로 바뀐 구절을 복원한다', () => {
  const before = '친구가 자기 우울증 치료 얘기를 하고 싶지는 않다고 했거든.';
  const after = '친구가 자기 건강 얘기를 하고 싶지는 않다고 했거든.';
  assert.deepEqual(receiptParts([text(after)], [text(before)]), [
    text('친구가 자기 '),
    { kind: 'change', before: '우울증 치료 ', after: '건강 ' },
    text('얘기를 하고 싶지는 않다고 했거든.'),
  ]);
  assert.deepEqual(receiptParts([text(after)]), [text(after)]);
  assert.deepEqual(receiptParts([text(before)], [text(before)]), [
    text(before),
  ]);
});

test('가림 토큰 양쪽과 여러 위치의 변경을 분리하고 실제 전송 문자열을 보존한다', () => {
  const before = [
    text('오늘 병원 '),
    mask,
    text(' 앞에서 불면증 상담 후 귀가'),
  ];
  const after = [text('오늘 '), mask, text(' 앞에서 건강 상담 후 무사히 귀가')];
  const parts = receiptParts(after, before);
  assert.deepEqual(
    parts.filter((p) => p.kind === 'change'),
    [
      { kind: 'change', before: '병원 ', after: '' },
      { kind: 'change', before: '불면증 ', after: '건강 ' },
      { kind: 'change', before: '', after: '무사히 ' },
    ],
  );
  assert.ok(parts.includes(mask));
  assert.equal(
    parts
      .map((p) =>
        p.kind === 'change' ? p.after : p.kind === 'mask' ? p.sent : p.text,
      )
      .join(''),
    '오늘 [PERSON_001] 앞에서 건강 상담 후 무사히 귀가',
  );
});
