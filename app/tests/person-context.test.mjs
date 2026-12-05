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
    String(JSON.parse(p).후보.find(([, label]) => label === '배우')[0]),
  );
  assert.equal(good[1].contextVerified, true);
  for (const vote of ['0', '1', 'garbled']) {
    const unstable = plans();
    await verifyPersonChoices(bundle, unstable, async () => vote);
    assert.equal(unstable[1].contextVerified, undefined);
  }
});
