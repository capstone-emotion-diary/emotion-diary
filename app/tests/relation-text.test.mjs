import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  canonicalRelation,
  containsRelation,
  extractRelation,
  withoutRelation,
} from '../modules/local-identity/relation-text.ts';

const cases = JSON.parse(
  readFileSync(
    new URL('./fixtures/profile-relation-text.json', import.meta.url),
    'utf8',
  ),
);

test('extract only a direct relationship assertion about the resolved name', () => {
  for (const [text, name, expected] of cases) {
    const start = Array.from(text.slice(0, text.indexOf(name))).length;
    const result = extractRelation(
      text,
      start,
      start + Array.from(name).length,
    );
    assert.deepEqual(result ? [result.old, result.new] : null, expected, text);
  }
});

test('retiring a specific relationship preserves distinct facts', () => {
  const label = '대학교 친구 · 회사 동료';
  assert.equal(canonicalRelation('직장 동료'), '회사 동료');
  assert.equal(containsRelation(label, '대학 친구'), true);
  assert.equal(containsRelation(label, '친구'), false);
  assert.equal(withoutRelation(label, '대학 친구').trim(), '· 회사 동료');
});
