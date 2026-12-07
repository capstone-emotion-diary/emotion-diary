import assert from 'node:assert/strict';
import test from 'node:test';
import {
  localEvidence,
  verifyPersonChoices,
} from '../modules/local-identity/person-context.ts';

test('checks the same registered identity in both orders using evidence local to this mention', async () => {
  const text = '민아는 “지후에게 공연을 맡길게”라고 말했다.';
  const candidates = ['배우', '연구원'].map((label, i) => ({
    entity_id: String(i),
    label,
    status: 'confirmed',
    alias_match: true,
  }));
  const m = { type: 'PERSON', surface: '지후', start: 5, end: 7, candidates };
  const bundle = { text, mentions: [{ surface: '민아', start: 0, end: 2 }, m] };
  assert.equal(localEvidence(bundle, m), '지후에게 공연을 맡길게');
  const plans = () => [
    { action: 'unresolved' },
    { action: 'existing', entityId: '0' },
  ];
  const good = plans();
  await verifyPersonChoices(bundle, good, async (_, p) =>
    p.includes('배우') ? '분류: 일치' : '분류: 다름',
  );
  assert.equal(good[1].contextVerified, true);
  for (const vote of ['분류: 다름', '분류: 일치', 'garbled']) {
    const unstable = plans();
    await verifyPersonChoices(bundle, unstable, async () => vote);
    assert.equal(unstable[1].contextVerified, undefined);
  }
});

test('uses the preceding turn for a bare name and can recover an existing identity from a new proposal', async () => {
  const names = ['팀원', '드럼 연주자'];
  const candidates = names.map((label, i) => ({
    label,
    entity_id: String(i),
    alias_match: true,
  }));
  const bundle = {
    text: '김수정',
    mentions: [
      {
        mention_id: 'm1',
        type: 'PERSON',
        start: 0,
        end: 3,
        surface: '김수정',
        candidates,
      },
    ],
  };
  const plans = [{ mentionId: 'm1', action: 'new' }];
  const previous = '드럼 연주자 김수정이 오늘 드럼을 쳤어.';
  let calls = 0;
  await verifyPersonChoices(
    bundle,
    plans,
    async (_, p) => {
      calls++;
      assert.ok(p.includes(previous.replace('김수정', '○○')));
      return p.includes('드럼 연주자\n') || p.endsWith(': 드럼 연주자')
        ? '분류: 일치'
        : '분류: 다름';
    },
    previous,
  );
  assert.equal(calls, 3);
  assert.equal(plans[0].action, 'existing');
  assert.equal(plans[0].entityId, '1');
});
