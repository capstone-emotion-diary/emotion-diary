import { requireOptionalNativeModule } from 'expo';

import contract from './link-contract.json';
import type { LinkBundle } from './types';
import { validateBundle } from './validation';
import { BackgroundConversation, conversationTransport } from './conversation';
import { nativeStorage } from './background';
import type { BackgroundPipeline } from './pipeline';
import { contractFor } from './judge-contract';
import {
  androidIdentityModels,
  type IdentityFormat,
  type NativeIdentity,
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
  options: { scope: string; server: string; token: string },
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
  );
}
type DeviceConfig = {
  server: string;
  token: string;
  scope: string;
  models: Parameters<typeof openBackgroundPipeline>[0];
};
let connection: Promise<BackgroundConversation> | undefined;
export function openDeviceConversation(): Promise<BackgroundConversation> {
  connection ??= (async () => {
    const module = requireOptionalNativeModule<{
      conversationConfig(): Promise<string>;
    }>('LocalIdentity');
    if (!module) throw new Error('Android 개발 빌드가 필요합니다.');
    const config: DeviceConfig = JSON.parse(await module.conversationConfig());
    const pipeline = await openBackgroundPipeline(config.models);
    return openBackgroundConversation(pipeline, config);
  })().catch((error) => {
    connection = undefined;
    throw error;
  });
  return connection;
}
export { BackgroundConversation } from './conversation';
export type { ConversationTransport } from './conversation';
export type { ConversationStyle } from './conversation-types';
