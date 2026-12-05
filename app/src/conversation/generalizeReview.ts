import type { Payload } from '../../modules/local-identity/pipeline-types.ts';
import {
  validateGeneralization,
  type LocalGeneralizer,
} from '../../modules/local-identity/generalization.ts';
import { stableJson } from '../../modules/local-identity/pipeline.ts';
import {
  reviewSensitive,
  STRICT_SENSITIVE,
} from '../settings/sensitivePolicy.ts';
import type { SentContent } from './sendCheck';

type Parts = SentContent['parts'];
export const sentText = (parts: Parts) =>
  parts.map((p) => (p.kind === 'text' ? p.text : p.sent)).join('');
const masks = (parts: Parts) => parts.filter((p) => p.kind === 'mask');
export const plainContext = (parts: Parts) =>
  parts.map((p) => (p.kind === 'text' ? p.text : ' ')).join('');

// Both first send and replay bind the approved wording to the same finalized tokens.
export function reviewedPayload(base: Payload, review?: SentContent): Payload {
  if (!review) return base;
  const { parts, sourceParts } = review;
  if (sentText(sourceParts ?? parts) !== base.masked_text)
    throw new Error('review_payload_mismatch');
  if (!sourceParts) return base;
  if (stableJson(masks(parts)) !== stableJson(masks(sourceParts)))
    throw new Error('review_payload_mismatch');
  const text = sentText(parts);
  validateGeneralization(base.masked_text, text);
  return { ...base, masked_text: text };
}

export async function generalizeReview(
  base: Payload,
  review: SentContent,
  model: LocalGeneralizer,
): Promise<SentContent> {
  reviewedPayload(base, review);
  // Use a prefix absent from the input, including user-entered bracketed text.
  let prefix = 'KEEP_';
  while (base.masked_text.includes('[' + prefix)) prefix += '_';
  const locked = masks(review.parts);
  const marks = locked.map((p, i) =>
    p.type === 'SENSITIVE' || p.type === 'ADDRESS'
      ? '[' + prefix + i + ']'
      : p.sent,
  );
  let i = 0;
  const input = review.parts
    .map((p) => (p.kind === 'text' ? p.text : marks[i++]))
    .join('');
  const { masked_text: output } = await model.protect({
    ...base,
    masked_text: input,
  });
  validateGeneralization(input, output);
  if (output === input) return review;
  const parts: Parts = [];
  let cursor = 0;
  for (const [index, mark] of marks.entries()) {
    const start = output.indexOf(mark, cursor);
    if (start < 0) throw new Error('generalization_token_mismatch');
    if (start > cursor)
      parts.push({ kind: 'text', text: output.slice(cursor, start) });
    parts.push(locked[index]);
    cursor = start + mark.length;
  }
  if (cursor < output.length)
    parts.push({ kind: 'text', text: output.slice(cursor) });
  const result = { ...review, sourceParts: review.parts, parts };
  reviewedPayload(base, result);
  // A rewrite may introduce a fresh sensitive expression outside the locked spans.
  if (reviewSensitive(result, STRICT_SENSITIVE).found)
    throw new Error('generalization_unreviewed_sensitive');
  const plain = plainContext(parts);
  if (plain.includes('[' + prefix))
    throw new Error('generalization_token_mismatch');
  for (const part of locked)
    if (part.original !== part.sent && plain.includes(part.original))
      throw new Error('generalization_unmasked_entity');
  return result;
}
