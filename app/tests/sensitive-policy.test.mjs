import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_SENSITIVE,
  reviewSensitive,
  policyKey,
} from '../src/settings/sensitivePolicy.ts';
import { approvedEditValues } from '../src/settings/sensitiveEditAttempt.ts';
import { maskSelection } from '../src/conversation/review.ts';
const review = (text, settings) =>
  reviewSensitive({ parts: [{ kind: 'text', text }], items: [] }, settings);
const sent = (result) =>
  result.content.parts
    .map((p) => (p.kind === 'text' ? p.text : p.sent))
    .join('');
test('네 범주에서 가림·일반화·알림을 따르고 원문·부정·행위자를 보존한다', () => {
  const cases = [
    ['health', '우울증 약', '약'],
    ['religion', '○○교회 수련회', '종교 모임'],
    ['politics', '○○당 집회', '모임 활동'],
    ['other', '범죄경력', '개인적인 일'],
  ];
  for (const [key, word, meaning] of cases)
    for (const mode of ['mask', 'meaning', 'notify']) {
      const settings = { ...DEFAULT_SENSITIVE, [key]: mode };
      const result = review('🙂 나는 ' + word + ' 이야기를 안 했다.', settings);
      assert.equal(result.found, true);
      assert.equal(result.notify, mode === 'notify');
      assert.equal(
        sent(result),
        '🙂 나는 ' +
          (mode === 'mask'
            ? '[민감정보]'
            : mode === 'meaning'
              ? meaning
              : word) +
          ' 이야기를 안 했다.',
      );
      assert.equal(result.content.items[0].detail, word);
      assert.equal(result.content.policyKey, policyKey(settings));
    }
});
test('서로 다른 범주와 기존 인물 가림을 섞어도 토큰을 보존한다', () => {
  const existing = {
    kind: 'mask',
    type: 'PERSON',
    label: '사람',
    original: '민지',
    sent: '[PERSON_001]',
    id: 'a',
  };
  const result = reviewSensitive(
    {
      parts: [
        existing,
        { kind: 'text', text: '는 우울증 약과 ○○당 집회를 언급했다.' },
      ],
      items: [],
    },
    { ...DEFAULT_SENSITIVE, politics: 'notify', health: 'mask' },
  );
  assert.equal(
    sent(result),
    '[PERSON_001]는 [민감정보]과 ○○당 집회를 언급했다.',
  );
  assert.equal(result.notify, true);
  for (const original of ['여행 표를 샀다', '회비를 몰래 꺼냈다'])
    assert.equal(sent(review(original, DEFAULT_SENSITIVE)), original);
});

test('일기 제목·본문을 함께 검토하고 취소하면 원문과 기존 기록을 보존한다', async () => {
  const values = ['우울증 약 상담', '○○교회 수련회에서 들은 이야기'];
  const attempt = {};
  const requests = [];
  let prompts = 0;
  const save = async (accept) => {
    const reviewed = await approvedEditValues(
      attempt,
      values,
      () => DEFAULT_SENSITIVE,
      async (message) => {
        prompts++;
        assert.match(message, /우울증 약 → 약/);
        assert.match(message, /○○교회 수련회 → 종교 모임/);
        return accept;
      },
    );
    attempt.beforeDispatch();
    requests.push({ request_id: 'fixed', reviewed });
  };
  await assert.rejects(save(false), /sensitive_edit_cancelled/);
  assert.deepEqual(requests, []);
  assert.deepEqual(attempt, {});
  assert.equal(values[0], '우울증 약 상담');
  await save(true);
  await save(true);
  assert.equal(prompts, 2);
  assert.deepEqual(requests[0], {
    request_id: 'fixed',
    reviewed: ['약 상담', '종교 모임에서 들은 이야기'],
  });
  assert.deepEqual(requests[1], requests[0]);
});

test('확인 중 설정 변경은 새 검토를 요구하고 응답 유실 후에는 승인 당시의 값으로 재전송한다', async () => {
  const attempt = {};
  const values = ['범죄경력과 우울증 약'];
  let settings = { ...DEFAULT_SENSITIVE, health: 'notify' };
  await assert.rejects(
    approvedEditValues(
      attempt,
      values,
      () => settings,
      async (message) => {
        assert.match(message, /확인 후 원문 전송/);
        settings = { ...settings, health: 'mask' };
        return true;
      },
    ),
    /privacy_settings_changed/,
  );
  assert.deepEqual(attempt, {});
  const accepted = await approvedEditValues(
    attempt,
    values,
    () => settings,
    async () => true,
  );
  assert.deepEqual(accepted, ['[민감정보]과 [민감정보]']);
  attempt.beforeDispatch();
  const key = attempt.approved.policyKey;
  settings = { ...settings, other: 'notify' };
  assert.deepEqual(
    await approvedEditValues(
      attempt,
      values,
      () => settings,
      () => assert.fail('중복 확인'),
    ),
    accepted,
  );
  assert.equal(attempt.approved.policyKey, key);
  assert.notEqual(key, policyKey(settings));
  await assert.rejects(
    approvedEditValues(
      {},
      values,
      () => undefined,
      () => assert.fail('미초기화'),
    ),
    /privacy_settings_loading/,
  );
});

test('나누어진 민감표현과 수동 선택에 범주 정책을 적용하고 확정 표시를 유지한다', () => {
  const settings = { ...DEFAULT_SENSITIVE, health: 'mask', religion: 'notify' };
  const checked = reviewSensitive(
    {
      parts: [
        { kind: 'text', text: '우울' },
        { kind: 'text', text: '증 약' },
      ],
      items: [],
    },
    settings,
  );
  assert.equal(sent(checked), '[민감정보]');
  const picked = maskSelection(
    [{ kind: 'text', text: '내 조용한믿음' }],
    { partIndex: 0, start: 2, end: 7 },
    { type: 'SENSITIVE', category: '종교·신념' },
    'manual',
    settings,
  );
  assert.equal(picked[1].sent, '조용한믿음');
  assert.equal(picked[1].sensitiveMode, 'notify');
  const fixed = maskSelection(
    checked.content.parts,
    { partIndex: 0, start: 0, end: 5 },
    { type: 'SENSITIVE', category: '종교·신념' },
    'override',
    settings,
  );
  assert.deepEqual(fixed, checked.content.parts);
});

test('최초 HTTP 요청 이전의 로컬 실패는 변경한 정책으로 다시 검토하고 실제 전송 이후에는 승인 당시 내용을 보존한다', async () => {
  const attempt = {};
  const values = ['우울증 약'];
  let settings = { ...DEFAULT_SENSITIVE, health: 'notify' };
  const review = () =>
    approvedEditValues(
      attempt,
      values,
      () => settings,
      async () => true,
    );
  assert.deepEqual(await review(), values);
  settings = { ...settings, health: 'mask' };
  assert.throws(() => attempt.beforeDispatch(), /privacy_settings_changed/);
  assert.equal(attempt.dispatched, undefined);
  assert.deepEqual(await review(), ['[민감정보]']);
  attempt.beforeDispatch();
  settings = { ...settings, health: 'notify' };
  assert.deepEqual(await review(), ['[민감정보]']);
});
