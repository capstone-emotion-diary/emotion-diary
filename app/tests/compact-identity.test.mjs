import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  compactGrammar,
  compactInput,
  expandDecisions,
} from '../modules/local-identity/compact.ts';
import { validateDecisions } from '../modules/local-identity/validation.ts';
import { contractFor } from '../modules/local-identity/judge-contract.ts';

const fixture = JSON.parse(
  readFileSync(
    new URL('./fixtures/compact-identity.json', import.meta.url),
    'utf8',
  ),
);
const { bundle, answer } = fixture;
const manifest = JSON.parse(
  readFileSync(
    new URL('../modules/local-identity/link-contract.json', import.meta.url),
    'utf8',
  ),
);

test('입력 압축은 Python과 같은 프롬프트·문법으로 기존 후보 ID·원문 인용 판정을 받는다', async () => {
  const judge = contractFor('input', manifest);
  const formats = ['legacy', 'input', 'compact'].map((format) =>
    contractFor(format, manifest),
  );
  assert.equal(new Set(formats.map((contract) => contract.identity)).size, 3);
  const native = {
    async judge(system, prompt, grammar) {
      const hashes = Object.fromEntries(
        Object.entries({ system, prompt, grammar }).map(([key, text]) => [
          key,
          createHash('sha256').update(text).digest('hex'),
        ]),
      );
      assert.deepEqual(hashes, fixture.inputSha256);
      return JSON.stringify(fixture.expected);
    },
  };
  const plans = await judge.decide(native, bundle);
  assert.deepEqual(plans, validateDecisions(fixture.expected, bundle));
  await assert.rejects(
    judge.decide(
      {
        async judge() {
          return JSON.stringify(answer);
        },
      },
      bundle,
    ),
    /invalid_link_object/,
  );
  await assert.rejects(
    judge.decide(native, { text: '<'.repeat(1800), mentions: [] }),
    /link_input_budget_exceeded/,
  );
});

test('모바일·Python 경로에서 인물은 공유하고 표현별 후보 순서와 관찰은 보존한다', () => {
  const packed = compactInput(bundle);
  assert.deepEqual(packed.people, fixture.people);
  assert.deepEqual(packed.quotes, fixture.quotes);
  assert.equal(packed.text, bundle.text);
  assert.deepEqual(
    packed.mentions,
    bundle.mentions.map((m, i) => ({
      ...m,
      candidates: fixture.candidateRows[i],
    })),
  );
  assert.equal(compactGrammar(bundle), fixture.grammar);
});

test('이모지 뒤 두 동명이인의 원문 위치와 앞선 표현 번호를 복원한다', () => {
  const result = expandDecisions(answer, bundle);
  assert.deepEqual(result, fixture.expected);
  const plans = validateDecisions(result, bundle);
  assert.equal(plans[0].entityId, 'school');
  assert.equal(plans[2].entityId, 'work');
  assert.equal(plans[3].entityId, 'work');
});

test('구간·후보 범위·유형·선행사 유효성을 복원 전에 검사한다', () => {
  for (const [at, decision] of [
    [0, ['existing', 1, 1]],
    [0, ['existing', '민수#3', 1]],
    [0, ['existing', '다른이름#1', 1]],
    [0, ['existing', true, 1]],
    [0, ['existing', '민수#1', true]],
    [0, ['existing', '민수#1', 3]],
    [0, ['existing', '민수#1', 0]],
    [0, ['mention', 3, 1]],
    [1, ['existing', '민수#1', 1]],
    [2, ['mention', 2, 1]],
    [3, ['hold', 0, 0]],
    [3, ['hold', 0, 1]],
  ]) {
    const rows = [...answer];
    rows[at] = decision;
    assert.throws(() => expandDecisions(rows, bundle), /invalid_link_decision/);
  }
  assert.throws(() => expandDecisions([], bundle), /invalid_link_coverage/);
});

test('같은 24자 접두사와 특수 문자가 있어도 허용된 전체 표지를 비교한다', () => {
  const shared = '#"\\\n가' + '😀'.repeat(18);
  assert.equal(Array.from(shared).length, 24);
  const edited = structuredClone(bundle);
  edited.mentions[0].candidates.forEach((candidate, index) => {
    candidate.canonical = shared + index;
  });
  const label = shared + '#2';
  assert.ok(
    compactInput(edited).mentions[0].candidates[1][0].startsWith(label + ' · '),
  );
  const prefix = JSON.stringify(
    JSON.stringify(['existing', label]).slice(0, -1) + ',',
  );
  assert.ok(compactGrammar(edited).split('\n')[1].includes(prefix));
  const rows = [...answer];
  rows[0] = ['existing', label, 2];
  assert.equal(expandDecisions(rows, edited).decisions[0].target, 'work');
  rows[2] = rows[0];
  assert.throws(() => expandDecisions(rows, edited), /invalid_link_decision/);
});
