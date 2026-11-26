import assert from 'node:assert/strict';
import test from 'node:test';

import {
  browserPeople,
  needsBrowserDiaryIdentity,
  parseBrowserDiaryIdentity,
  restoreBrowserDiary,
} from '../src/diary/browserDiaryIdentity.ts';
import { splitRestored } from '../src/diary/types.ts';

const scope = {
  server: 'https://journal.example.test',
  accountId: 'account_demo',
};
const document = {
  version: 1,
  server_origin: scope.server,
  account_id: scope.accountId,
  registry_id: 'synthetic-registry-a',
  entries: { '[PERSON_001]': '민서', '[ORG_001]': '푸른 학교' },
};
const parse = (value = document) =>
  parseBrowserDiaryIdentity(JSON.stringify(value), scope);

test('only the current account and API origin can import a minimal mapping', () => {
  assert.equal(parse().registryId, document.registry_id);
  for (const change of [
    { account_id: 'account_another' },
    { server_origin: 'https://another.example.test' },
  ]) {
    assert.throws(
      () => parse({ ...document, ...change }),
      /browser_identity_scope_mismatch/,
    );
  }
  for (const change of [
    { token: 'synthetic-unused-value' },
    { version: 2 },
    { registry_id: '../different' },
    { entries: { '[PHONE_001]': '가상 연락처' } },
    { entries: { '[PERSON_001]': '다른 [PERSON_002]' } },
    { entries: { '[PERSON_001]': '이름 010-1234-5678' } },
    { entries: { '[PERSON_001]': '이름 example@example.test' } },
  ]) {
    assert.throws(() => parse({ ...document, ...change }));
  }
});

test('restoration leaves absent or unauthorized tokens and wire text unchanged', () => {
  const row = {
    masked_title: '[ORG_001]에서의 하루',
    masked_text: '🙂 [PERSON_001]와 [PERSON_002], [ORG_001], [EMAIL_001]',
    allowed_entity_refs: [
      { type: 'PERSON', token: '[PERSON_001]' },
      { type: 'PERSON', token: '[PERSON_002]' },
      { type: 'ORGANIZATION', token: '[ORG_001]' },
      { type: 'EMAIL', token: '[EMAIL_001]' },
    ],
  };
  const entries = parse().entries;
  const local = restoreBrowserDiary(row, entries);
  assert.equal(local.title, '푸른 학교에서의 하루');
  assert.equal(local.body, '🙂 민서와 [PERSON_002], 푸른 학교, [EMAIL_001]');
  assert.deepEqual(
    splitRestored(local.body, local.restored)
      .filter(({ span }) => span)
      .map(({ text, span }) => [text, span.sentAs]),
    [
      ['민서', '[PERSON_001]'],
      ['푸른 학교', '[ORG_001]'],
    ],
  );
  assert.equal(
    row.masked_text,
    '🙂 [PERSON_001]와 [PERSON_002], [ORG_001], [EMAIL_001]',
  );
  assert.equal(needsBrowserDiaryIdentity(row, entries), true);

  const unauthorized = {
    ...row,
    allowed_entity_refs: [
      { type: 'EMAIL', token: '[EMAIL_001]' },
      { type: 'PERSON', token: '[ORG_001]' },
      null,
    ],
  };
  assert.equal(restoreBrowserDiary(unauthorized, entries), undefined);
  assert.equal(needsBrowserDiaryIdentity(unauthorized), false);
});

test('a title can have confirmed names when the body stays masked', () => {
  const row = {
    masked_title: '[PERSON_001]와 산책',
    masked_text: '가린 연락처 [EMAIL_001]',
    allowed_entity_refs: [
      { type: 'PERSON', token: '[PERSON_001]' },
      { type: 'EMAIL', token: '[EMAIL_001]' },
    ],
  };
  const { entries } = parse();
  assert.deepEqual(restoreBrowserDiary(row, entries), {
    title: '민서와 산책',
    body: row.masked_text,
    restored: [],
  });
  assert.equal(needsBrowserDiaryIdentity(row, entries), false);
});

test('the People tab keeps independently imported registries separate', () => {
  const { registryId, entries } = parse();
  const rows = browserPeople(
    new Map([
      [registryId, entries],
      ['second-registry', new Map([['[PERSON_001]', '다른 사람']])],
    ]),
  );
  assert.deepEqual(
    rows.map(({ name, type, status }) => [name, type, status]),
    [
      ['민서', 'PERSON', 'confirmed'],
      ['푸른 학교', 'ORGANIZATION', 'confirmed'],
      ['다른 사람', 'PERSON', 'confirmed'],
    ],
  );
  assert.equal(new Set(rows.map(({ id }) => id)).size, 3);
  assert.deepEqual(browserPeople(new Map()), []);
});
