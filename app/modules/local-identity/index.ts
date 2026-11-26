import { requireOptionalNativeModule } from 'expo';

import contract from './link-contract.json';
import type { LinkBundle } from './types';
import { validateBundle } from './validation';
import { BackgroundConversation, conversationTransport } from './conversation';
import { nativeStorage } from './background';
import { readStoredPeople } from './people';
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
  detectEntities: models.detectEntities,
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
export type { LocalPerson } from './people';

export async function readDevicePeople(server: string, userId: string) {
  return readStoredPeople(nativeStorage(runtime()), server, userId);
}

/** Uses the same native SQLite scope as masking; no UI or account token is persisted. */
export function openBackgroundConversation(
  pipeline: BackgroundPipeline,
  options: {
    scope: string;
    server: string;
    token: string;
    onUnauthorized?: () => void;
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
    async (method, path, body) => {
      try {
        return await transport(method, path, body);
      } catch (cause) {
        if (cause instanceof Error && cause.message === 'http_status_401')
          options.onUnauthorized?.();
        throw cause;
      }
    },
  );
}

type DeviceConfig = {
  server?: string;
  token?: string;
  scope?: string;
  models: Parameters<typeof openBackgroundPipeline>[0];
};

type DeviceAccess =
  | { kind: 'demo' }
  | {
      kind: 'account';
      server: string;
      token: string;
      userId: string;
      onUnauthorized: () => void;
    };

async function deviceConfig(): Promise<DeviceConfig> {
  const module = requireOptionalNativeModule<{
    conversationConfig(): Promise<string>;
  }>('LocalIdentity');
  if (!module) throw new Error('android_conversation_unavailable');
  const raw = await module.conversationConfig();
  try {
    const config: unknown = JSON.parse(raw);
    if (!config || typeof config !== 'object' || Array.isArray(config))
      throw new Error('conversation_config_invalid');
    return config as DeviceConfig;
  } catch {
    throw new Error('conversation_config_invalid');
  }
}

export async function deviceConversationOrigin() {
  return (await deviceConfig()).server;
}

let deviceConversation:
  { key: string; promise: Promise<BackgroundConversation> } | undefined;
let openQueue: Promise<unknown> = Promise.resolve();

export function resetDeviceConversation() {
  deviceConversation = undefined;
}

export function openDeviceConversation(
  access: DeviceAccess,
): Promise<BackgroundConversation> {
  const key =
    access.kind === 'demo'
      ? 'demo'
      : [access.server, access.userId, access.token].join('\0');
  if (deviceConversation?.key === key) return deviceConversation.promise;

  const promise: Promise<BackgroundConversation> = openQueue
    .then(async () => {
      if (deviceConversation?.promise !== promise)
        throw new Error('account_session_changed');
      const { models, server, token, scope } = await deviceConfig();
      const options =
        access.kind === 'account'
          ? {
              server: access.server,
              token: access.token,
              scope: access.userId,
              onUnauthorized: access.onUnauthorized,
            }
          : server && token && scope
            ? { server, token, scope }
            : undefined;
      if (!options) throw new Error('conversation_config_missing');
      const pipeline = await openBackgroundPipeline(models);
      if (deviceConversation?.promise !== promise)
        throw new Error('account_session_changed');
      return openBackgroundConversation(pipeline, options);
    })
    .catch((error) => {
      if (deviceConversation?.promise === promise) resetDeviceConversation();
      throw error;
    });
  deviceConversation = { key, promise };
  openQueue = promise.catch(() => {});
  return promise;
}

export { BackgroundConversation } from './conversation';
export type { ConversationTransport } from './conversation';
export type { ConversationStyle } from './conversation-types';
