import {
  conversationNative,
  openBackgroundConversation,
  openBackgroundPipeline,
  type ConversationTransport,
} from '../../modules/local-identity';
import type { PipelineOptions } from '../../modules/local-identity/android-models';

type DeviceConfig = {
  server: string;
  service_server?: string;
  scope?: string;
  token?: string;
  models: PipelineOptions;
};
export async function getDeviceConfig(): Promise<DeviceConfig> {
  const raw = await conversationNative().readConversationConfig();
  if (!raw) throw new Error('conversation_config_missing');
  try {
    const config = JSON.parse(raw);
    if (!config || typeof config !== 'object' || !config.models)
      throw new Error();
    return config;
  } catch {
    throw new Error('conversation_config_invalid');
  }
}
export async function accountConversation(
  server: string,
  scope: string,
  request: ConversationTransport,
) {
  const config = await getDeviceConfig();
  const pipeline = await openBackgroundPipeline(config.models);
  return openBackgroundConversation(pipeline, { server, scope, request });
}
export async function demoConversation() {
  const { server, scope, token, models } = await getDeviceConfig();
  if (!scope || !token) throw new Error('conversation_config_missing');
  const pipeline = await openBackgroundPipeline(models);
  return openBackgroundConversation(pipeline, { server, scope, token });
}
export function newRequestId(): string {
  return conversationNative().uuid();
}
