import type { IdentityFormat, JudgeContract } from './android-models.ts';
import { compactGrammar, compactInput, expandDecisions } from './compact.ts';
import { decisionGrammar } from './grammar.ts';
import { stableJson } from './pipeline.ts';
import { validateBundle, validateDecisions } from './validation.ts';

type LinkContract = {
  system: string;
  compactSystem: string;
  inputGuide: string;
  maxBundleCodePoints: number;
};

export function contractFor(
  format: IdentityFormat,
  contract: LinkContract,
): JudgeContract {
  const identities = {
    legacy: 'qwen-llama-b11879-v3',
    input: 'qwen-llama-b11879-input-v3',
    compact: 'qwen-llama-b11879-compact-v3',
  };
  if (!Object.prototype.hasOwnProperty.call(identities, format))
    throw new Error('invalid_identity_format');
  const packed = format !== 'legacy';
  const short = format === 'compact';
  const systems = {
    legacy: contract.system,
    input: contract.system + '\n' + contract.inputGuide,
    compact: contract.compactSystem,
  };
  const system = systems[format];
  return {
    identity: identities[format],
    system,
    async decide(native, bundle) {
      validateBundle(bundle);
      const prompt = (
        packed ? stableJson(compactInput(bundle)) : JSON.stringify(bundle)
      ).replace(/</g, '\\u003c');
      if (packed && Array.from(prompt).length > contract.maxBundleCodePoints) {
        throw new Error('link_input_budget_exceeded');
      }
      const raw = await native.judge(
        system,
        prompt,
        short ? compactGrammar(bundle) : decisionGrammar(bundle),
      );
      const value: unknown = JSON.parse(raw);
      return validateDecisions(
        short ? expandDecisions(value, bundle) : value,
        bundle,
      );
    },
  };
}
