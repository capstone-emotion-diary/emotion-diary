import {
  conversationNative,
  openBackgroundConversation,
  openBackgroundPipeline,
  type BackgroundConversation,
} from '../../modules/local-identity';
import type { PipelineOptions } from '../../modules/local-identity/android-models';

// The development server has one account scope. Its credentials are provisioned
// on the device, independent of the placeholder email/password login screen.
type DeviceConfig = {
  server: string;
  scope: string;
  token: string;
  models: PipelineOptions;
};

async function openClient() {
  const raw = await conversationNative().readConversationConfig();
  if (!raw) throw new Error('conversation_config_missing');
  try {
    const config: DeviceConfig = JSON.parse(raw);
    const pipeline = await openBackgroundPipeline(config.models);
    return openBackgroundConversation(pipeline, config);
  } catch {
    throw new Error('conversation_config_invalid');
  }
}

let client: Promise<BackgroundConversation> | undefined;

export function getConversationClient(): Promise<BackgroundConversation> {
  client ??= openClient().catch((error) => {
    client = undefined;
    throw error;
  });
  return client;
}

export function newRequestId(): string {
  return conversationNative().uuid();
}
