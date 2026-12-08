import { assertMaskedContacts, stableJson } from './pipeline.ts';
import type { Payload } from './pipeline-types.ts';

export type ClassifierDecision = { score: number; truncated: boolean };
export interface GeneralizationRuntime {
  identity: string;
  classify(text: string): Promise<ClassifierDecision>;
  clean(text: string): Promise<string>;
}
export interface LocalGeneralizer {
  identity: string;
  protect(message: Payload): Promise<Payload>;
}
const tokens = /\[(?:PERSON|ORG|PHONE|EMAIL)_[0-9]{3,}\]/g;
const bracket = /\[[^\]\r\n]*\]/g;
// Match the known Cleaner phrase as a whole and skip protected bracket spans.
const cleanerHealthObject =
  /\[[^\]\r\n]*\]|(?<![\p{L}\p{N}_])건강 이야기을(?![\p{L}\p{N}_])/gu;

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

/** Preserve whitespace; an over-budget sentence is blocked, never silently truncated. */
export function createLocalGeneralizer(
  runtime: GeneralizationRuntime,
): LocalGeneralizer {
  if (!runtime.identity.trim())
    throw new Error('invalid_generalization_identity');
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
          !Number.isFinite(decision.score) ||
          decision.score < 0 ||
          decision.score > 1 ||
          typeof decision.truncated !== 'boolean'
        )
          throw new Error('invalid_generalization_classification');
        if (decision.truncated)
          throw new Error('generalization_sentence_too_long');
        let result = decision.score >= 0.5 ? await runtime.clean(piece) : piece;
        if (typeof result !== 'string')
          throw new Error('invalid_generalization_output');
        if (result !== piece && !piece.includes('건강 이야기을')) {
          result = result.replace(cleanerHealthObject, (match) =>
            match.startsWith('[') ? match : '건강 이야기를',
          );
        }
        validateGeneralization(piece, result);
        output.push(result);
      }
      const text = output.join('');
      validateGeneralization(message.masked_text, text);
      return { ...message, masked_text: text };
    },
  };
}
