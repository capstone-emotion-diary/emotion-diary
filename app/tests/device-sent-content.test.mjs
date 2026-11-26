import assert from 'node:assert/strict';
import test from 'node:test';

import {
  previewDeviceMasking,
  sentDeviceMasking,
} from '../src/conversation/deviceSentContent.ts';

test('device sent view preserves the exact masked wire text and local originals', () => {
  const prepared = {
    text: '🙂 민수, 민수에게 test@example.test로 연락했다.',
    spans: [
      { type: 'PERSON', mentionId: 'm1', start: 2, end: 4, surface: '민수' },
      { type: 'PERSON', mentionId: 'm2', start: 6, end: 8, surface: '민수' },
      {
        type: 'EMAIL',
        mentionId: 'm3',
        start: 11,
        end: 28,
        surface: 'test@example.test',
      },
    ],
  };
  const wire = '🙂 [PERSON_001], [PERSON_001]에게 [EMAIL_001]로 연락했다.';
  const finalized = {
    payload: { masked_text: wire },
    snapshot: [
      { mentionId: 'm1', token: '[PERSON_001]', surface: '민수' },
      { mentionId: 'm2', token: '[PERSON_001]', surface: '민수' },
      { mentionId: 'm3', token: '[EMAIL_001]', surface: 'test@example.test' },
    ],
  };
  const preview = previewDeviceMasking(prepared);
  const sent = sentDeviceMasking(finalized);
  const join = (content, value) =>
    content.parts
      .map((part) => (part.kind === 'text' ? part.text : part[value]))
      .join('');
  assert.equal(join(preview, 'original'), prepared.text);
  assert.equal(join(sent, 'sent'), wire);
  assert.equal(join(sent, 'original'), prepared.text);
  assert.equal(sent.items.length, 2);
});
