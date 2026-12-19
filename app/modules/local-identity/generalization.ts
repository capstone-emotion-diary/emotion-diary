import { assertMaskedContacts, stableJson } from './pipeline.ts';
import type { Payload } from './pipeline-types.ts';

export type ClassifierDecision = { score: number; truncated: boolean };
export interface GeneralizationRuntime {
  identity: string;
  threshold: number;
  classify(text: string): Promise<ClassifierDecision>;
  clean(text: string): Promise<string>;
}
export interface LocalGeneralizer {
  identity: string;
  protect(message: Payload): Promise<Payload>;
}
const tokens = /\[(?:PERSON|ORG|PHONE|EMAIL)_[0-9]{3,}\]/g;
const bracket = /\[[^\]\r\n]*\]/g;

/** Structural checks only; this does not assess the meaning of the generated text. */
export function validateGeneralization(input: string, output: string): void {
  if (
    !output.trim() ||
    Array.from(output).length > 20000 ||
    /<\||<\/?think>/.test(output)
  )
    throw new Error('invalid_generalization_output');
  if (
    /\[(?:PERSON|ORG|PHONE|EMAIL)_/i.test(output.replace(tokens, '')) ||
    stableJson(input.match(tokens) ?? []) !==
      stableJson(output.match(tokens) ?? []) ||
    stableJson(input.match(bracket) ?? []) !==
      stableJson(output.match(bracket) ?? [])
  )
    throw new Error('generalization_token_mismatch');
  assertMaskedContacts(output);
}

const isProbability = (value: number) =>
  Number.isFinite(value) && value >= 0 && value <= 1;

/** 공백은 보존하고 분류 한도를 넘는 문장은 전송하지 않는다. */
export function createLocalGeneralizer(
  runtime: GeneralizationRuntime,
): LocalGeneralizer {
  if (!runtime.identity.trim())
    throw new Error('invalid_generalization_identity');
  const { threshold } = runtime;
  if (!isProbability(threshold))
    throw new Error('invalid_generalization_threshold');
  return {
    identity: runtime.identity,
    async protect(message) {
      assertMaskedContacts(message.masked_text);
      const pieces = message.masked_text.split(/((?<=[.!?。！？])[\s]+|\n+)/u);
      if (pieces.length > 129) throw new Error('generalization_input_too_long');
      const output: string[] = [];
      for (const piece of pieces) {
        if (!piece.trim()) {
          output.push(piece);
          continue;
        }
        const decision = await runtime.classify(piece);
        if (
          !decision ||
          !isProbability(decision.score) ||
          typeof decision.truncated !== 'boolean'
        )
          throw new Error('invalid_generalization_classification');
        // 분류 한도를 넘은 문장도 점수 0으로 반환되므로 먼저 확인한다.
        if (decision.truncated)
          throw new Error('generalization_sentence_too_long');
        const result =
          decision.score >= threshold ? await runtime.clean(piece) : piece;
        if (typeof result !== 'string')
          throw new Error('invalid_generalization_output');
        validateGeneralization(piece, result);
        output.push(result);
      }
      const text = output.join('');
      validateGeneralization(message.masked_text, text);
      return { ...message, masked_text: text };
    },
  };
}
