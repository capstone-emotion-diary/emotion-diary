import type {
  Finalized,
  Prepared,
} from '../../modules/local-identity/pipeline-types';
import type { SentContent } from './sendCheck';

const labels = {
  PERSON: '사람',
  ORG: '기관',
  PHONE: '전화',
  EMAIL: '이메일',
} as const;

export function previewDeviceMasking(prepared: Prepared): SentContent {
  const text = Array.from(prepared.text);
  const parts: SentContent['parts'] = [];
  const items: SentContent['items'] = [];
  let cursor = 0;
  for (const span of prepared.spans) {
    if (cursor < span.start)
      parts.push({
        kind: 'text',
        text: text.slice(cursor, span.start).join(''),
      });
    const type = span.type === 'ORGANIZATION' ? 'ORG' : span.type;
    const label = labels[type];
    const id = span.mentionId;
    parts.push({
      kind: 'mask',
      id,
      type,
      label,
      sent: label,
      original: span.surface,
    });
    items.push({ id, type, label, detail: span.surface });
    cursor = span.end;
  }
  if (cursor < text.length)
    parts.push({ kind: 'text', text: text.slice(cursor).join('') });
  return { parts, items };
}

export function sentDeviceMasking(finalized: Finalized): SentContent {
  const wire = finalized.payload.masked_text;
  const parts: SentContent['parts'] = [];
  const items: SentContent['items'] = [];
  const listed = new Set<string>();
  let cursor = 0;
  let index = 0;
  for (const match of wire.matchAll(
    /\[(PERSON|ORG|PHONE|EMAIL)_[0-9]{3,}\]/g,
  )) {
    const [token, category] = match;
    const snapshot = finalized.snapshot[index++];
    if (!snapshot || snapshot.token !== token)
      return { parts: [{ kind: 'text', text: wire }], items: [] };
    if (cursor < match.index)
      parts.push({ kind: 'text', text: wire.slice(cursor, match.index) });
    const type = category as keyof typeof labels;
    const label = labels[type];
    const id = snapshot.mentionId;
    parts.push({
      kind: 'mask',
      id,
      type,
      label,
      sent: token,
      original: snapshot.surface,
    });
    if (!listed.has(token)) {
      listed.add(token);
      items.push({ id, type, label, detail: snapshot.surface });
    }
    cursor = match.index + token.length;
  }
  if (index !== finalized.snapshot.length)
    return { parts: [{ kind: 'text', text: wire }], items: [] };
  if (cursor < wire.length)
    parts.push({ kind: 'text', text: wire.slice(cursor) });
  return { parts, items };
}
