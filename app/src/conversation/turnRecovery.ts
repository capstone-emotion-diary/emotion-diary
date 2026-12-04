import type { Payload } from '../../modules/local-identity/pipeline-types';
import { stableJson } from '../../modules/local-identity/pipeline.ts';

export type TurnRecovery =
  | { kind: 'edit' | 'new'; requestId: string }
  | { kind: 'regenerate'; requestId: string; attempt: number };
export function recoveryAction(
  requestId: string,
  message: Payload,
  code?: string,
  pending?: unknown,
): TurnRecovery | undefined {
  if (
    pending &&
    typeof pending === 'object' &&
    'request_id' in pending &&
    pending.request_id === requestId &&
    'status' in pending &&
    pending.status === 'unresolved' &&
    'attempt' in pending &&
    typeof pending.attempt === 'number' &&
    Number.isSafeInteger(pending.attempt) &&
    pending.attempt > 0 &&
    'message' in pending &&
    stableJson(pending.message) === stableJson(message)
  )
    return { kind: 'regenerate', requestId, attempt: pending.attempt };
  if (
    [
      'conversation_message_too_long',
      'invalid_text',
      'unmasked_contact',
      'invalid_entity_refs',
      'invalid_conversation_fields',
    ].includes(code ?? '')
  )
    return { kind: 'edit', requestId };
  if (
    [
      'conversation_closed',
      'context_limit_reached',
      'conversation_memory_changed_start_new_session',
    ].includes(code ?? '')
  )
    return { kind: 'new', requestId };
}
export function failureText(
  code: string | undefined,
  recovery: TurnRecovery | undefined,
) {
  if (recovery?.kind === 'regenerate' || code === 'bedrock_outcome_unknown')
    return '이전 응답의 완료 여부를 확인할 수 없어요. 다시 생성하면 모델 호출 비용이 한 번 더 발생할 수 있어요.';
  if (recovery?.kind === 'new')
    return '이 대화에는 더 쓸 수 없어요. 새 대화에서 이어 주세요.';
  if (code === 'conversation_message_too_long')
    return '가린 문장이 서버의 길이 제한을 넘었어요. 메시지를 나누어 보내 주세요.';
  if (recovery?.kind === 'edit')
    return '서버가 이 메시지를 받지 않았어요. 메시지를 고치거나 취소해 주세요.';
  return '답변을 확인하지 못했어요. 같은 요청으로 다시 시도할 수 있어요.';
}
