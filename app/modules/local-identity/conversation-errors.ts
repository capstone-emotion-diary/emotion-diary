export const editableRejections = new Set([
  'conversation_message_too_long',
  'invalid_text',
  'unmasked_contact',
  'invalid_entity_refs',
  'invalid_conversation_fields',
]);
export const terminalRejections = new Set([
  'conversation_closed',
  'context_limit_reached',
  'conversation_memory_changed_start_new_session',
]);

const known = new Set([
  'conversation_memory_changed_start_new_session',
  'bedrock_outcome_unknown',
  'stale_regeneration_attempt',
  ...editableRejections,
  ...terminalRejections,
  'stale_conversation_revision',
  'stale_conversation_style',
  'conversation_not_found',
  'conversation_style_not_configured',
  'conversation_model_not_configured',
  'conversation_closed',
  'conversation_busy',
  'diary_already_confirmed',
  'diary_draft_not_found',
  'diary_source_limit',
  'no_diary_material',
  'stale_diary_revision',
]);
export function conversationError(code: unknown, fallback: string): string {
  return typeof code === 'string' && known.has(code) ? code : fallback;
}
