import assert from 'node:assert/strict';
import test from 'node:test';
import {
  createLocalGeneralizer,
  validateGeneralization,
} from '../modules/local-identity/generalization.ts';

const payload = (masked_text) => ({
  schema_version: '2.0',
  policy_version: 'pii-v4',
  request_id: 'r',
  masked_text,
  entity_refs: [{ type: 'PERSON', token: '[PERSON_001]' }],
  active_types: ['PERSON', 'ORGANIZATION', 'PHONE', 'EMAIL'],
});

test('classify sentences after masking, clean only O, preserve separators and metadata', async () => {
  const seen = [],
    cleaned = [];
  const generalizer = createLocalGeneralizer({
    identity: 'test-v1',
    async classify(text) {
      seen.push(text);
      return { score: text.includes('보호') ? 0.5 : 0.1, truncated: false };
    },
    async clean(text) {
      cleaned.push(text);
      return text.replace('보호 세부사항', '일부 내용');
    },
  });
  const source = payload(
    '[PERSON_001]과 산책했다.  보호 세부사항이 있다.\n오늘은 쉬었다.',
  );
  const output = await generalizer.protect(source);
  assert.equal(
    output.masked_text,
    '[PERSON_001]과 산책했다.  일부 내용이 있다.\n오늘은 쉬었다.',
  );
  assert.equal(seen.length, 3);
  assert.equal(cleaned.length, 1);
  assert.deepEqual(output.entity_refs, source.entity_refs);
  assert.equal(source.masked_text.includes('보호 세부사항'), true);
});

test('allow lost, repeated, changed, reordered and invented tokens without repairing text', () => {
  const source = '[PERSON_001] [ORG_001] [PERSON_001]';
  for (const output of [
    '[PERSON_001] [ORG_001]',
    '[PERSON_001] [ORG_001] [PERSON_002]',
    '[ORG_001] [PERSON_001] [PERSON_001]',
    source + ' [REDACTED]',
    source + ' [PHONE_001]',
    '[Person_001]',
    '[PERSON_001',
  ])
    assert.doesNotThrow(() => validateGeneralization(source, output));
});

test('return changed token text verbatim and rebuild refs from remaining valid tokens', async () => {
  for (const output of [
    '개인적인 일이다.',
    '[Person_001]과 이야기했다.',
    '[ORG_003] [ORG_003]',
  ]) {
    const p = createLocalGeneralizer({
      identity: 'test',
      classify: async () => ({ score: 1, truncated: false }),
      clean: async () => output,
    });
    const result = await p.protect(payload('[PERSON_001]과 이야기했다.'));
    assert.equal(result.masked_text, output);
    assert.deepEqual(
      result.entity_refs,
      output.includes('[ORG_003]')
        ? [{ type: 'ORGANIZATION', token: '[ORG_003]' }]
        : [],
    );
  }
});

test('reject empty, over-budget and control headers but allow generated contacts', () => {
  for (const output of [
    '',
    ' '.repeat(10),
    'x'.repeat(20001),
    '<|im_start|>assistant',
    '<think>secret',
  ])
    assert.throws(
      () => validateGeneralization('hello', output),
      /invalid_generalization_output/,
    );
  assert.doesNotThrow(() => validateGeneralization('hello', 'new@example.com'));
  assert.doesNotThrow(() => validateGeneralization('hello', '010-0000-1234'));
});

test('classifier errors, truncation and cleaner errors propagate without plaintext fallback', async () => {
  for (const decision of [
    { score: NaN, truncated: false },
    { score: 1.1, truncated: false },
    { score: 0, truncated: true },
  ]) {
    const p = createLocalGeneralizer({
      identity: 'test',
      classify: async () => decision,
      clean: async () => {
        throw new Error('must_not_call');
      },
    });
    await assert.rejects(
      p.protect(payload('hello')),
      /invalid_generalization_classification|generalization_sentence_too_long/,
    );
  }
  const p = createLocalGeneralizer({
    identity: 'test',
    classify: async () => ({ score: 1, truncated: false }),
    clean: async () => {
      throw new Error('generalization_model_missing');
    },
  });
  await assert.rejects(
    p.protect(payload('hello')),
    /generalization_model_missing/,
  );
});
