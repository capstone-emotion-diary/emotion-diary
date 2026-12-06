import type { BackgroundConversation } from '../../modules/local-identity/conversation.ts';
import type {
  Confirmation,
  Prepared,
  Span,
} from '../../modules/local-identity/pipeline-types.ts';
import type { PreparedSend, SentContent, WhoCheck } from './sendCheck';

export type ReviewClient = Pick<BackgroundConversation, 'prepare' | 'finalize'>;
type Part = SentContent['parts'][number];

function entityType(part: Part): Span['type'] | undefined {
  if (
    part.kind === 'text' ||
    part.type === 'SENSITIVE' ||
    part.type === 'ADDRESS'
  )
    return undefined;
  return part.type === 'ORG' ? 'ORGANIZATION' : part.type;
}

export type ReviewedTurn = {
  prepared: Prepared;
  content: SentContent;
  // Map each pipeline mention back to its editable chip on this device.
  partIds: string[];
};

export async function applyReview(
  client: ReviewClient,
  initial: Prepared,
  content: SentContent,
  newId: () => string,
): Promise<ReviewedTurn> {
  const original = content.parts
    .map((p) => (p.kind === 'text' ? p.text : p.original))
    .join('');
  if (original !== initial.text) throw new Error('invalid_review_source');
  let text = '';
  let offset = 0;
  const spans: Span[] = [];
  const partIds: string[] = [];
  for (const part of content.parts) {
    const type = entityType(part);
    // Address and sensitive categories are fixed local replacements. Their
    // original surfaces must never enter the conversation payload or registry.
    const surface =
      part.kind === 'text' ? part.text : type ? part.original : part.sent;
    const end = offset + Array.from(surface).length;
    if (type && part.kind === 'mask') {
      spans.push({ type, surface, start: offset, end });
      partIds.push(part.id);
    }
    text += surface;
    offset = end;
  }
  const matches = (prepared: Prepared) =>
    prepared.text === text &&
    prepared.spans.length === spans.length &&
    prepared.spans.every(
      (span, index) =>
        span.type === spans[index].type &&
        span.start === spans[index].start &&
        span.end === spans[index].end,
    );
  const prepared = matches(initial)
    ? initial
    : await client.prepare(initial.sessionId, newId(), text, {
        reviewed: spans,
        reviewOf: initial.requestId,
      });
  // The pipeline always adds raw contacts and protected references. Reject an
  // attempted release rather than silently sending a different reviewed text.
  if (!matches(prepared)) throw new Error('required_mask_released');
  return { prepared, content, partIds };
}

export function blockingIdentity(
  prepared: Prepared,
  confirmations: Confirmation[] = [],
) {
  return prepared.plans.find(
    (p) =>
      p.action === 'unresolved' &&
      (p.requiresAliasReview ||
        prepared.spans.find((span) => span.mentionId === p.mentionId)?.type !==
          'PERSON') &&
      !confirmations.some((c) => c.mentionId === p.mentionId),
  );
}

export function pendingIdentity(
  turn: ReviewedTurn,
  confirmations: Confirmation[],
): WhoCheck | undefined {
  const { prepared, partIds } = turn;
  const plan = blockingIdentity(prepared, confirmations);
  if (!plan) return;
  const index = prepared.spans.findIndex((s) => s.mentionId === plan.mentionId);
  const mention = prepared.bundle.mentions.find(
    (m) => m.mention_id === plan.mentionId,
  );
  if (!mention || index < 0) throw new Error('invalid_link_plan');
  return {
    partId: partIds[index],
    ...(plan.requiresAliasReview ? { requiresAliasReview: true } : {}),
    surface: mention.surface,
    quote: prepared.text,
    candidates: mention.candidates.map((c) => ({
      entityId: c.entity_id,
      name: c.canonical,
      aliases: c.aliases ?? [],
      confirmed: c.status === 'confirmed',
    })),
  };
}

export async function finalizeReview(
  client: ReviewClient,
  turn: ReviewedTurn,
  confirmations: Confirmation[],
  previewOnly = false,
  generalize?: BackgroundConversation['generalizeTurn'],
): Promise<PreparedSend> {
  const { prepared, content } = turn;
  const { requestId, sessionId } = prepared;
  const payload = await client.finalize(
    sessionId,
    requestId,
    confirmations,
    previewOnly,
  );
  const tokens =
    payload.masked_text.match(/\[(?:PERSON|ORG|EMAIL|PHONE)_\d{3,}\]/g) ?? [];
  let index = 0;
  const parts = content.parts.map((part) =>
    part.kind === 'mask' && entityType(part)
      ? { ...part, sent: tokens[index++] }
      : part,
  );
  const shown = parts
    .map((p) => (p.kind === 'mask' ? p.sent : p.text))
    .join('');
  if (index !== tokens.length || shown !== payload.masked_text)
    throw new Error('review_payload_mismatch');
  return {
    requestId,
    confirmations,
    sentContent: generalize
      ? await generalize(sessionId, payload, { ...content, parts })
      : { ...content, parts },
  };
}
