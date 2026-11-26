// 09 오류·재전송: 마스킹 모듈·대화 서버 오류 코드를 화면 문구로 바꾸는 곳.
// 코드는 app/modules/local-identity/(pipeline.ts, conversation.ts)가 던지는 값이다.
// 문구에는 원문·이름·토큰을 넣지 않는다.

export type ErrorView =
  // 내 메시지 아래 빨간 상자. 보내지 않은 메시지.
  | { kind: 'blocked'; text: string; action: string }
  // 내 메시지 아래 주황 줄. 앱이 알아서 다시 보내는 중.
  | { kind: 'retrying'; text: string }
  // AI 답 자리의 카드. 답을 받았지만 보여줄 수 없음.
  | { kind: 'hidden_reply'; title: string; text: string; action: string }
  // 그 밖의 실패. 내 메시지 아래 빨간 상자.
  | { kind: 'failed'; text: string; action: string };

const RETRYING = new Set([
  'bedrock_outcome_unknown',
  'conversation_busy',
  'local_conversation_busy',
  'http_response_too_large',
]);

const HIDDEN_REPLY = new Set([
  'generated_token_not_allowed',
  'generated_unmasked_contact',
  'invalid_conversation_refs',
  'invalid_conversation_reply',
  'roundtrip_mismatch',
  'roundtrip_token_order',
]);

export function errorView(code: string): ErrorView {
  if (code === 'unmasked_contact')
    return {
      kind: 'blocked',
      text: '보내지 않았어요. 가린 뒤에도 연락처가 남아 있어요. 연락처를 다시 확인해 주세요.',
      action: '메시지 고치기',
    };
  if (RETRYING.has(code) || code.startsWith('http_status_'))
    return { kind: 'retrying', text: '연결이 끊겨 다시 보내는 중…' };
  if (HIDDEN_REPLY.has(code))
    return {
      kind: 'hidden_reply',
      title: '답변을 보여줄 수 없어요',
      text: '확인되지 않은 정보가 섞여 있어 표시하지 않았어요.',
      action: '다시 시도',
    };
  if (code === 'conversation_closed')
    return {
      kind: 'failed',
      text: '이미 끝난 대화라 보내지 않았어요.',
      action: '새 대화 시작',
    };
  return {
    kind: 'failed',
    text: '보내지 못했어요. 잠시 뒤 다시 시도해 주세요.',
    action: '다시 시도',
  };
}
