import { assertMaskedContacts } from './pipeline.ts';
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
export function generalizedRefs(text: string): Payload['entity_refs'] {
  return [...new Set(text.match(tokens) ?? [])].sort().map((token) => ({
    type: token.startsWith('[ORG_')
      ? 'ORGANIZATION'
      : (token.slice(1, token.indexOf('_')) as 'PERSON' | 'PHONE' | 'EMAIL'),
    token,
  }));
}

/** Structural checks only; this does not assess the meaning of the generated text. */
export function validateGeneralization(_input: string, output: string): void {
  if (
    !output.trim() ||
    Array.from(output).length > 20000 ||
    /<\||<\/?think>/.test(output)
  )
    throw new Error('invalid_generalization_output');
  // Token loss, changes and reordering are explicitly permitted. Do not repair
  // the model's text here; server-side protocol validation remains independent.
  assertMaskedContacts(output);
}

/** Preserve whitespace; an over-budget sentence is blocked, never silently truncated. */
export function createLocalGeneralizer(
  runtime: GeneralizationRuntime,
): LocalGeneralizer {
  if (!runtime.identity.trim())
    throw new Error('invalid_generalization_identity');
  return {
    identity: `${runtime.identity}:token-forward-v1`,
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
        const result =
          decision.score >= 0.5 ? await runtime.clean(piece) : piece;
        if (typeof result !== 'string')
          throw new Error('invalid_generalization_output');
        validateGeneralization(piece, result);
        output.push(result);
      }
      const text = output.join('');
      validateGeneralization(message.masked_text, text);
      return {
        ...message,
        masked_text: text,
        entity_refs: generalizedRefs(text),
      };
    },
  };
}
export const unavailableGeneralizer: LocalGeneralizer = {
  identity: 'generalization-unavailable',
  async protect() {
    throw new Error('generalization_not_configured');
  },
};
