import assert from 'node:assert/strict';
import test from 'node:test';

import {
  codePointToUtf16,
  validateDecisions,
} from '../modules/local-identity/validation.ts';

const bundle = {
  text: '😀김민수와 걔가 왔다',
  mentions: [
    {
      mention_id: 'm1',
      type: 'PERSON',
      surface: '김민수',
      start: 1,
      end: 4,
      candidates: [{ entity_id: 'person-a', canonical: '김민수' }],
      alias_overflow: false,
    },
    {
      mention_id: 'm2',
      type: 'PERSON',
      surface: '걔',
      start: 6,
      end: 7,
      candidates: [],
      alias_overflow: false,
    },
  ],
};
const d = (mention_id, action, target = '', evidence = '김민수') => ({
  mention_id,
  action,
  target,
  evidence,
});

test('기존 대상과 대명사 연결', () => {
  const plans = validateDecisions(
    {
      decisions: [
        d('m1', 'link_existing', 'person-a'),
        d('m2', 'link_mention', 'm1'),
      ],
    },
    bundle,
  );
  assert.equal(plans[0].entityId, 'person-a');
  assert.equal(plans[1].entityId, 'person-a');
});

test('새 이름과 대명사는 같은 그룹', () => {
  const plans = validateDecisions(
    { decisions: [d('m1', 'create_new'), d('m2', 'link_mention', 'm1')] },
    bundle,
  );
  assert.equal(plans[0].newGroup, 'm1');
  assert.equal(plans[1].newGroup, 'm1');
});

test('후보 밖 대상·후방 참조·누락·허구 근거 거부', () => {
  for (const decisions of [
    [d('m1', 'link_existing', 'invented'), d('m2', 'unresolved', '', '')],
    [d('m1', 'link_mention', 'm2'), d('m2', 'unresolved', '', '')],
    [d('m1', 'create_new')],
    [d('m1', 'create_new', '', '없는 근거'), d('m2', 'unresolved', '', '')],
  ]) {
    assert.throws(() => validateDecisions({ decisions }, bundle));
  }
});

test('근거 없는 연결과 별칭 후보 초과는 보류', () => {
  const changed = structuredClone(bundle);
  changed.mentions[0].alias_overflow = true;
  const plans = validateDecisions(
    {
      decisions: [
        d('m1', 'link_existing', 'person-a'),
        d('m2', 'link_mention', 'm1'),
      ],
    },
    changed,
  );
  assert.equal(plans[0].action, 'unresolved');
  assert.equal(plans[1].action, 'unresolved');
});

test('Python 코드 포인트와 JS UTF-16의 이모지 오프셋', () => {
  assert.equal(codePointToUtf16(bundle.text, 1), 2);
  assert.equal(
    bundle.text.slice(
      codePointToUtf16(bundle.text, 1),
      codePointToUtf16(bundle.text, 4),
    ),
    '김민수',
  );
  assert.throws(() => codePointToUtf16(bundle.text, -1));
});

test('대명사만으로 신규 인물 생성하지 않음', () => {
  const reference = {
    text: '걔가 왔다',
    mentions: [{ ...bundle.mentions[1], mention_id: 'm1', start: 0, end: 1 }],
  };
  assert.equal(
    validateDecisions(
      { decisions: [d('m1', 'create_new', '', '걔')] },
      reference,
    )[0].action,
    'unresolved',
  );
});
