import assert from 'node:assert/strict';
import test from 'node:test';
import { restoreDiaryTokens } from '../modules/local-identity/diary-restoration.ts';

test('person and organization particles follow the restored Hangul ending', () => {
  for (const kind of ['PERSON', 'ORG']) {
    const token = `[${kind}_001]`;
    for (const [name, source, expected] of [
      ['민수', '은', '는'],
      ['지민', '는', '은'],
      ['민수', '이', '가'],
      ['지민', '가', '이'],
      ['박서진', '가', '이'],
      ['중앙대학교', '을', '를'],
      ['서울대병원', '를', '을'],
      ['민수', '과', '와'],
      ['지민', '와', '과'],
      ['중앙대학교', '으로', '로'],
      ['서울대병원', '로', '으로'],
      ['서울', '으로', '로'],
    ])
      assert.equal(
        restoreDiaryTokens(`${token}${source} 갔다.`, () => name),
        `${name}${expected} 갔다.`,
      );
  }
});

test('preserve multiple tokens, repetition, spacing and punctuation', () => {
  const names = { '[PERSON_001]': '민수', '[ORG_001]': '서울대병원' };
  const source =
    '[PERSON_001]과\n[ORG_001]는 조용했다. [PERSON_001]은요, [ORG_001]로도 갔다!';
  assert.equal(
    restoreDiaryTokens(source, (token) => names[token]),
    '민수와\n서울대병원은 조용했다. 민수는요, 서울대병원으로도 갔다!',
  );
  assert.equal(
    restoreDiaryTokens('[PERSON_001]과', () => '민수'),
    '민수와',
  );
  assert.equal(
    restoreDiaryTokens('[PERSON_001] 와 갔다.', () => '지민'),
    '지민 와 갔다.',
  );
});

test('do not change PHONE/EMAIL particles, other words or unsupported readings', () => {
  assert.equal(
    restoreDiaryTokens('[PHONE_001]은 [EMAIL_001]으로', (t) =>
      t.startsWith('[PHONE') ? '010-0000-0002' : 'sample@example.com',
    ),
    '010-0000-0002은 sample@example.com으로',
  );
  for (const suffix of [
    '과학관',
    '이름',
    '가방',
    '로봇',
    '이라고',
    '이랑',
    '이다',
  ])
    assert.equal(
      restoreDiaryTokens('[PERSON_001]' + suffix, () => '민수'),
      '민수' + suffix,
    );
  for (const name of ['KAIST', '기관2', '민수(동료)'])
    assert.equal(
      restoreDiaryTokens('[ORG_001]은', () => name),
      name + '은',
    );
  assert.equal(
    restoreDiaryTokens('[PERSON_001]은', () => '민수'),
    '민수는',
  );
  assert.equal(
    restoreDiaryTokens('과학관은 넓었다.', () => {
      throw new Error('unexpected');
    }),
    '과학관은 넓었다.',
  );
});

test('restore each token once and propagate authorization failures', () => {
  const seen = [];
  const result = restoreDiaryTokens('[PERSON_001]은 [ORG_001]과', (token) => {
    seen.push(token);
    return token === '[PERSON_001]' ? '[ORG_999]' : '학교';
  });
  assert.deepEqual(seen, ['[PERSON_001]', '[ORG_001]']);
  assert.equal(result, '[ORG_999]은 학교와');
  assert.throws(
    () =>
      restoreDiaryTokens('[PERSON_999]과', () => {
        throw new Error('generated_token_not_allowed');
      }),
    /generated_token_not_allowed/,
  );
});
