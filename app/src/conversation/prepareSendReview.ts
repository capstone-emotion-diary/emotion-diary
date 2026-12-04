import {
  contactSpans,
  verifiedSpans,
} from '../../modules/local-identity/pipeline.ts';
import type { Span } from '../../modules/local-identity/pipeline-types';
import type { SentContent } from './sendCheck';

type DetectEntities = (text: string) => Promise<Span[]>;
export type SendReview = {
  content: SentContent;
  needsReview: boolean;
  detectionFailed: boolean;
};

export async function prepareSendReview(
  text: string,
  detect?: DetectEntities,
): Promise<SendReview> {
  const points = Array.from(text);
  const contacts = contactSpans(text);
  let spans: Span[];
  let detectionFailed = false;
  try {
    let entities: Span[] = [];
    if (detect) {
      const input = [...points];
      for (const { start, end } of contacts) input.fill(' ', start, end);
      const remaining = input.join('');
      if (remaining.trim()) {
        try {
          entities = await detect(remaining);
        } catch {
          detectionFailed = true;
        }
      }
    }
    spans = verifiedSpans(text, entities);
  } catch {
    // Keep known contact masks and ask the user to review the complete draft.
    spans = contacts.sort((a, b) => a.start - b.start);
    detectionFailed = true;
  }

  return reviewFromSpans(text, spans, detectionFailed);
}

export function reviewFromSpans(
  text: string,
  spans: Span[],
  detectionFailed = false,
): SendReview {
  const points = Array.from(text);
  const content: SentContent = { parts: [], items: [] };
  let cursor = 0;
  let needsReview = detectionFailed;
  for (const span of spans) {
    const { start, end, surface, type } = span;
    if (start > cursor)
      content.parts.push({
        kind: 'text',
        text: points.slice(cursor, start).join(''),
      });
    const id = `span-${start}-${end}`;
    const label = {
      PERSON: '사람',
      ORGANIZATION: '기관',
      PHONE: '전화',
      EMAIL: '이메일',
    }[type];
    const maskType = type === 'ORGANIZATION' ? 'ORG' : type;
    if (type === 'PERSON' || type === 'ORGANIZATION') needsReview = true;
    content.parts.push({
      kind: 'mask',
      id,
      label,
      type: maskType,
      original: surface,
      sent: label,
    });
    content.items.push({ id, label, type: maskType, detail: surface });
    cursor = end;
  }
  if (cursor < points.length)
    content.parts.push({ kind: 'text', text: points.slice(cursor).join('') });
  return { content, needsReview, detectionFailed };
}
