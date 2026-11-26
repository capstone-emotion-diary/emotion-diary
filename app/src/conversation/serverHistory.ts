import type { LocalConversation, LocalMessage } from './local';

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

// GET /v1/conversations/{id} (chat show). Project only the two masked texts.
export function readServerHistory(value: unknown): LocalConversation {
  if (
    !record(value) ||
    typeof value.session_id !== 'string' ||
    typeof value.created_at !== 'string' ||
    !Array.isArray(value.turns) ||
    (value.status !== 'active' && value.status !== 'closed') ||
    (value.style !== 'guided' &&
      value.style !== 'listening' &&
      value.style !== 'comforting')
  )
    throw Error('invalid_history');
  const startedAt = new Date(value.created_at);
  if (!Number.isFinite(startedAt.getTime())) throw Error('invalid_date');
  const messages: LocalMessage[] = [];
  const seen = new Set<string>();
  for (const turn of value.turns) {
    if (
      !record(turn) ||
      typeof turn.request_id !== 'string' ||
      !turn.request_id ||
      seen.has(turn.request_id) ||
      !record(turn.user) ||
      !record(turn.assistant) ||
      turn.user.request_id !== turn.request_id ||
      typeof turn.user.masked_text !== 'string' ||
      !turn.user.masked_text.trim() ||
      typeof turn.assistant.masked_reply !== 'string' ||
      !turn.assistant.masked_reply.trim() ||
      !Array.isArray(turn.user.entity_refs)
    )
      throw Error('invalid_turn');
    seen.add(turn.request_id);
    messages.push(
      {
        id: 'user-' + turn.request_id,
        from: 'user',
        text: turn.user.masked_text,
        masked: turn.user.entity_refs.length > 0,
      },
      {
        id: 'ai-' + turn.request_id,
        from: 'ai',
        text: turn.assistant.masked_reply,
      },
    );
  }
  if (!messages.length) throw Error('empty_history');
  return {
    id: value.session_id,
    style: value.style,
    startedAt,
    status: value.status,
    messages,
  };
}
