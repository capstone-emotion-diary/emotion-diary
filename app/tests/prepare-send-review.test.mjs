import assert from 'node:assert/strict';
import test from 'node:test';
import { prepareSendReview } from '../src/conversation/prepareSendReview.ts';

test('확정 연락처만 있는 문장은 가린 상태로 바로 진행한다', async () => {
  const result = await prepareSendReview('🙂 010-1234-5678 / me@example.test');
  assert.equal(result.needsReview, false);
  assert.deepEqual(
    result.content.items.map((item) => item.type),
    ['PHONE', 'EMAIL'],
  );
  assert.equal(
    result.content.parts
      .map((p) => (p.kind === 'mask' ? p.sent : p.text))
      .join(''),
    '🙂 전화 / 이메일',
  );
});

test('기기 모델이 찾은 미확인 인물과 기관은 검토한다', async () => {
  const result = await prepareSendReview('🙂 민지 새봄병원', async () => [
    { type: 'PERSON', surface: '민지', start: 2, end: 4 },
    { type: 'ORGANIZATION', surface: '새봄병원', start: 5, end: 9 },
  ]);
  assert.equal(result.needsReview, true);
  assert.equal(result.detectionFailed, false);
  assert.deepEqual(
    result.content.items.map((item) => item.detail),
    ['민지', '새봄병원'],
  );
});

test('모델이 찾지 않은 대명사와 호칭은 마스킹 후보로 추가하지 않는다', async () => {
  const text = '🙂 걔가 왔다. 그분이 우리 팀장한테 연락했다.';
  const result = await prepareSendReview(text, async () => []);
  assert.equal(result.needsReview, false);
  assert.equal(result.detectionFailed, false);
  assert.deepEqual(result.content.items, []);
  assert.deepEqual(result.content.parts, [{ kind: 'text', text }]);
});

test('탐지 실패 시 연락처 가림을 유지하고 반드시 확인한다', async () => {
  const result = await prepareSendReview(
    '🙂 그 사람 번호 010-1234-5678',
    async () => {
      throw Error('unavailable');
    },
  );
  assert.equal(result.detectionFailed, true);
  assert.equal(result.needsReview, true);
  assert.deepEqual(
    result.content.items.map((item) => item.type),
    ['PHONE'],
  );
});
