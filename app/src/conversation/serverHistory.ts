import type { DiaryEntry } from '../diary/types';
import type { LocalConversation, LocalMessage } from './local';

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

export type ServerHistory = {
  conversation: LocalConversation;
  diary?: DiaryEntry;
};

function readConfirmedDiary(
  value: unknown,
  date: Date,
  turnIds: Set<string>,
): DiaryEntry {
  if (
    !record(value) ||
    value.status !== 'confirmed' ||
    typeof value.entry_id !== 'string' ||
    !value.entry_id.trim() ||
    typeof value.masked_text !== 'string' ||
    !value.masked_text.trim() ||
    !Array.isArray(value.source_request_ids) ||
    !value.source_request_ids.length ||
    value.source_request_ids.some((id) => !turnIds.has(id)) ||
    new Set(value.source_request_ids).size !== value.source_request_ids.length
  )
    throw Error('invalid_diary');

  return {
    id: value.entry_id,
    date,
    body: value.masked_text,
    status: 'confirmed',
    sourceCount: value.source_request_ids.length,
    restored: [],
  };
}

// GET /v1/conversations/{id} (chat show), with an optional confirmed diary.
export function readServerHistory(value: unknown): ServerHistory {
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
    const memory = turn.memory;
    const memorySourceIds = new Set<string>();
    if (record(memory) && memory.status === 'provided') {
      if (!Array.isArray(memory.sources)) throw Error('invalid_memory_sources');
      for (const source of memory.sources) {
        if (
          !record(source) ||
          typeof source.request_id !== 'string' ||
          !source.request_id.trim()
        )
          throw Error('invalid_memory_sources');
        memorySourceIds.add(source.request_id);
      }
    }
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
        memorySources: memorySourceIds.size,
        memorySourceIds: Array.from(memorySourceIds),
      },
    );
  }
  if (!messages.length) throw Error('empty_history');
  return {
    conversation: {
      id: value.session_id,
      style: value.style,
      startedAt,
      status: value.status,
      messages,
    },
    diary:
      value.diary === undefined
        ? undefined
        : readConfirmedDiary(value.diary, startedAt, seen),
  };
}
