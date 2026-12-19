import { fetch as streamFetch } from 'expo/fetch';
import { requireOptionalNativeModule } from 'expo';

import {
  createLocalGeneralizer,
  type ClassifierDecision,
} from './generalization';
import assets from './android/src/main/assets/generalization-assets.json';
import contract from './link-contract.json';
import type { LinkBundle } from './types';
import { validateBundle } from './validation';
import { resolvePersonPlans } from './person-context';
import { BackgroundConversation, conversationTransport } from './conversation';
import { nativeStorage } from './background';
import type { BackgroundPipeline } from './pipeline';
import { contractFor } from './judge-contract';
import {
  androidIdentityModels,
  type IdentityFormat,
  type NativeIdentity,
} from './android-models';

function generalization() {
  const module = requireOptionalNativeModule<{
    classifyGeneralization(text: string): Promise<ClassifierDecision>;
    cleanGeneralization(text: string): Promise<string>;
  }>('LocalIdentity');
  if (!module?.classifyGeneralization || !module.cleanGeneralization)
    throw new Error('generalization_requires_android_build');
  return module;
}

function runtime(): NativeIdentity {
  const module = requireOptionalNativeModule<NativeIdentity>('LocalIdentity');
  if (!module) {
    throw new Error(
      'Android 개발 빌드에서 LocalIdentity 모듈을 사용할 수 있습니다.',
    );
  }
  return module;
}

const models = androidIdentityModels(runtime, (format) =>
  contractFor(format, contract),
);
export const localIdentity = {
  preload: models.preload,
  loadModel: models.loadModel,
  detectEntities: models.detectEntities,
  getLoadedModelInfo: models.getLoadedModelInfo,
  async decide(bundle: LinkBundle, format?: IdentityFormat) {
    validateBundle(bundle);
    return resolvePersonPlans(bundle, await models.decide(bundle, format));
  },
  cancel: models.cancel,
  unload: models.unload,
};
export const openBackgroundPipeline = models.open;

export function conversationNative() {
  const native = requireOptionalNativeModule<
    NativeIdentity & { readConversationConfig(): Promise<string | null> }
  >('LocalIdentity');
  if (!native?.readConversationConfig)
    throw new Error('conversation_native_unavailable');
  return native;
}

export type { QwenModelInfo } from './android-models';
export type { LinkBundle, LinkPlan } from './types';
export type { Confirmation, Payload, Prepared, Span } from './pipeline-types';

/** Uses the same native SQLite scope as masking; no UI or account token is persisted. */
export function openBackgroundConversation(
  pipeline: BackgroundPipeline,
  options: { scope: string; server: string } & (
    | { token: string }
    | { request: import('./conversation').ConversationTransport }
  ),
) {
  const native = runtime();
  const server = new URL(options.server).origin;
  const transport =
    'request' in options
      ? options.request
      : conversationTransport(options.server, options.token, streamFetch);
  return new BackgroundConversation(
    nativeStorage(native),
    pipeline,
    options.scope,
    server,
    () => native.uuid(),
    transport,
    createLocalGeneralizer({
      identity: assets.identity,
      threshold: assets.threshold,
      classify: (text) => generalization().classifyGeneralization(text),
      clean: (text) => generalization().cleanGeneralization(text),
    }),
  );
}
export { BackgroundConversation } from './conversation';
export type { ConversationTransport } from './conversation';
export type { ConversationStyle } from './conversation-types';
