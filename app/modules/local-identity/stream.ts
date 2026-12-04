import { conversationError } from './conversation-errors.ts';
export type PreviewReply = (text: string) => void;
type StreamReader = {
  read(): Promise<{ done: boolean; value?: Uint8Array }>;
  cancel(): Promise<unknown>;
  releaseLock(): void;
};

// 대괄호 이후에는 유효한 토큰의 범위를 최종 응답으로 확인할 때까지 표시하지 않는다.
export function previewText(text: string): string {
  return /^[가-힣\s.,!?…。！？‘’“”]*/u.exec(text)?.[0] ?? '';
}
export async function readTurnStream(
  reader: StreamReader,
  preview: PreviewReply,
): Promise<unknown> {
  const decoder = new TextDecoder('utf-8', { fatal: true });
  let buffer = '';
  let accumulated = '';
  let bytes = 0;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (value) bytes += value.byteLength;
      if (bytes > 2000000) throw new Error('http_response_too_large');
      buffer += decoder.decode(value, { stream: !done });
      let boundary: RegExpExecArray | null;
      while ((boundary = /\r?\n\r?\n/.exec(buffer))) {
        const frame = buffer.slice(0, boundary.index);
        buffer = buffer.slice(boundary.index + boundary[0].length);
        const lines = frame.split(/\r?\n/);
        const event = lines
          .find((l) => l.startsWith('event:'))
          ?.slice(6)
          .trim();
        if (!event && lines.every((l) => !l || l.startsWith(':'))) continue;
        const data = JSON.parse(
          lines
            .filter((l) => l.startsWith('data:'))
            .map((l) => l.slice(5).trimStart())
            .join('\n'),
        );
        if (event === 'done' && data && typeof data === 'object') return data;
        if (event === 'error') {
          throw new Error(
            conversationError(data?.error, 'conversation_stream_failed'),
          );
        }
        if (event === 'reset') accumulated = '';
        else if (
          event === 'delta' &&
          typeof data?.text === 'string' &&
          accumulated.length + data.text.length <= 20000
        )
          accumulated += data.text;
        else throw new Error('invalid_stream_event');
        preview(previewText(accumulated));
      }
      if (done) throw new Error('conversation_stream_interrupted');
    }
  } catch (cause) {
    preview('');
    throw cause;
  } finally {
    try {
      await reader.cancel();
    } finally {
      reader.releaseLock();
    }
  }
}
