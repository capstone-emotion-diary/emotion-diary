import { requireOptionalNativeModule } from 'expo';

import contract from './link-contract.json';
import type { LinkBundle } from './types';
import { validateBundle } from './validation';
import { BackgroundConversation, conversationTransport } from './conversation';
import { nativeStorage } from './background';
import type { BackgroundPipeline } from './pipeline';
import { createLocalGeneralizer } from './generalization';
import type { ClassifierDecision } from './generalization';
import generalizationAssets from './android/src/main/assets/generalization-assets.json';
import { contractFor } from './judge-contract';
import {
  androidIdentityModels,
  type IdentityFormat,
  type NativeIdentity,
  type QwenModelInfo,
} from './android-models';

function runtime(): NativeIdentity {
  const module = requireOptionalNativeModule<NativeIdentity>('LocalIdentity');
  if (!module) {
    throw new Error(
      'Android 개발 빌드에서 LocalIdentity 모듈을 사용할 수 있습니다.',
    );
  }
  return module;
}

type NativeGeneralization = {
  classifyGeneralization(text: string): Promise<ClassifierDecision>;
  cleanGeneralization(text: string): Promise<string>;
  getCleanerPlacement(): Promise<Pick<
    QwenModelInfo,
    'backend' | 'device' | 'gpuModelBytes' | 'fallbackReason'
  > | null>;
  cancelGeneralization(): void;
  unloadGeneralization(): Promise<void>;
};
function generalizationRuntime(): NativeGeneralization {
  const module =
    requireOptionalNativeModule<NativeGeneralization>('LocalIdentity');
  if (!module) throw new Error('generalization_requires_android_build');
  return module;
}
export const localGeneralization = {
  getCleanerPlacement: () => generalizationRuntime().getCleanerPlacement(),
  cancel: () => generalizationRuntime().cancelGeneralization(),
  unload: () => generalizationRuntime().unloadGeneralization(),
};

const models = androidIdentityModels(runtime, (format) =>
  contractFor(format, contract),
);
export const localIdentity = {
  loadModel: models.loadModel,
  getLoadedModelInfo: models.getLoadedModelInfo,
  async decide(bundle: LinkBundle, format?: IdentityFormat) {
    validateBundle(bundle);
    return models.decide(bundle, format);
  },
  cancel: models.cancel,
  unload: models.unload,
};
export const openBackgroundPipeline = models.open;

export type { QwenModelInfo } from './android-models';
export type { LinkBundle, LinkPlan } from './types';
export type { Confirmation, Payload, Prepared, Span } from './pipeline-types';

/** Uses the same native SQLite scope as masking; no UI or account token is persisted. */
export function openBackgroundConversation(
  pipeline: BackgroundPipeline,
  options: {
    scope: string;
    server: string;
    token: string;
    maxMessageChars?: number;
  },
) {
  const native = runtime();
  const server = new URL(options.server).origin;
  const transport = conversationTransport(options.server, options.token);
  return new BackgroundConversation(
    nativeStorage(native),
    pipeline,
    options.scope,
    server,
    () => native.uuid(),
    transport,
    createLocalGeneralizer({
      identity: generalizationAssets.identity,
      classify: (text) => generalizationRuntime().classifyGeneralization(text),
      clean: (text) => generalizationRuntime().cleanGeneralization(text),
    }),
    options.maxMessageChars,
  );
}
export { BackgroundConversation } from './conversation';
export type { ConversationTransport } from './conversation';
export type { ConversationStyle } from './conversation-types';
