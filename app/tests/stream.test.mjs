import test from 'node:test';
import assert from 'node:assert/strict';
import { readTurnStream } from '../modules/local-identity/stream.ts';
function input(frames) {
  const data = new TextEncoder().encode(frames.join(''));
  let i = 0;
  return {
    read: async () =>
      i < data.length
        ? { done: false, value: data.slice(i, ++i) }
        : { done: true },
    cancel: async () => {},
    releaseLock() {},
  };
}
test('UTF-8 청크와 reset을 처리하고 확정 전 토큰·연락처를 보류한다', async () => {
  const seen = [];
  const result = await readTurnStream(
    input([
      'event: delta\r\ndata: {"text":"안녕하세요 ["}\r\n\r\n',
      'event: delta\ndata: {"text":"PERSON_001]"}\n\n',
      'event: reset\ndata: {}\n\n',
      'event: delta\ndata: {"text":"좋아요 010"}\n\n',
      'event: done\ndata: {"revision":2}\n\n',
    ]),
    (t) => seen.push(t),
  );
  assert.deepEqual(seen, ['안녕하세요 ', '안녕하세요 ', '', '좋아요 ']);
  assert.deepEqual(result, { revision: 2 });
});
test('끊김과 결과 불명에는 확정 응답을 만들지 않는다', async () => {
  await assert.rejects(
    readTurnStream(input(['event: delta\ndata: {"text":"가"}\n\n']), () => {}),
    /interrupted/,
  );
  await assert.rejects(
    readTurnStream(
      input(['event: error\ndata: {"error":"bedrock_outcome_unknown"}\n\n']),
      () => {},
    ),
    /bedrock_outcome_unknown/,
  );
});
