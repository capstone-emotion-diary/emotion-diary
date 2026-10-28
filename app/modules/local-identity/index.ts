import { requireOptionalNativeModule } from 'expo';

import contract from './link-contract.json';
import type { LinkBundle, LinkPlan } from './types';
import { validateBundle, validateDecisions } from './validation';

type NativeIdentity = {
  loadModel(
    filename: string,
    sha256: string,
  ): Promise<{
    sha256: string;
    runtime: string;
    abi: string;
  }>;
  judge(system: string, bundle: string): Promise<string>;
  cancel(): void;
  unload(): Promise<void>;
};

function runtime(): NativeIdentity {
  const module = requireOptionalNativeModule<NativeIdentity>('LocalIdentity');
  if (!module) {
    throw new Error(
      'Android 개발 빌드에서 LocalIdentity 모듈을 사용할 수 있습니다.',
    );
  }
  return module;
}

export const localIdentity = {
  loadModel: (filename: string, sha256: string) =>
    runtime().loadModel(filename, sha256),
  async decide(bundle: LinkBundle): Promise<LinkPlan[]> {
    validateBundle(bundle);
    // 입력 JSON 안의 ChatML 제어 문자가 실제 역할 토큰으로 해석되지 않게 한다.
    const encoded = JSON.stringify(bundle).replace(/</g, '\\u003c');
    const raw = await runtime().judge(contract.system, encoded);
    return validateDecisions(JSON.parse(raw) as unknown, bundle);
  },
  cancel: () => runtime().cancel(),
  unload: () => runtime().unload(),
};

export type { LinkBundle, LinkPlan } from './types';
