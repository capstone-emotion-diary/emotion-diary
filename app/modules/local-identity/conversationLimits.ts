export const CONVERSATION_ORIGINAL_LIMIT = 2000;
export const DEFAULT_MASKED_LIMIT = 3000;
export const LEGACY_MASKED_LIMIT = 2000;

export class MaskedMessageTooLong extends Error {
  readonly limit: number;
  constructor(limit: number) {
    super('conversation_message_too_long');
    this.limit = limit;
  }
}

export function assertMaskedLength(text: string, limit: number) {
  if (Array.from(text).length > limit) throw new MaskedMessageTooLong(limit);
}

export function conversationInputError(failure: unknown) {
  if (failure instanceof MaskedMessageTooLong)
    return `가린 문장이 이 서버의 한도 ${failure.limit}자를 넘었어요. 입력을 줄여 다시 보내 주세요.`;
  const message = failure instanceof Error ? failure.message : '';
  if (message === 'generalization_sentence_too_long')
    return '민감한 말을 확인하기에 한 문장이 너무 길어요. 줄을 나눠 다시 보내 주세요.';
  if (
    /generalization_model_missing|generalization_checksum_mismatch|generalization_requires_android_build/.test(
      message,
    )
  )
    return '기기의 ‘민감한 말 돌려 말하기’ 모델을 확인하지 못했어요. 메시지는 보내지 않았어요.';
  if (/generalization_/.test(message))
    return '민감한 말을 바꾼 결과를 확인하지 못했어요. 입력한 내용을 유지했으니 다시 확인해 주세요.';
  switch (message) {
    case 'privacy_settings_changed':
      return '민감정보 설정이 바뀌었어요. 입력한 내용을 다시 확인해 주세요.';
    case 'required_mask_released':
    case 'contact_span_conflict':
    case 'unmasked_contact':
      return '연락처와 필수 가림 표시는 유지해 주세요. 아직 보내지 않았어요.';
    case 'link_input_budget_exceeded':
    case 'identity_input_budget_exceeded':
    case 'identity_context_budget_exceeded':
    case 'identity_output_budget_exceeded':
      return '인물과 별칭을 한 번에 확인하기에는 내용이 많아요. 입력을 보존했어요. 문장을 나누어 보내 주세요.';
    case 'conversation_limits_unavailable':
      return '서버의 입력 한도를 확인하지 못했어요. 입력을 보존했어요. 연결을 확인하고 다시 시도해 주세요.';
    case 'conversation_original_too_long':
      return `원문을 ${CONVERSATION_ORIGINAL_LIMIT}자 이내로 줄여 주세요.`;
    default:
      return '기기에서 가림 처리를 마치지 못했어요. 입력한 내용을 확인하고 다시 시도해 주세요.';
  }
}
