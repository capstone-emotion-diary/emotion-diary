import type { Payload } from './pipeline-types.ts';
export type Binding = { entityId: string; canonical: string };
// 세션 생성 때 고르는 대화 방식. 서버 style 값과 같다(docs/conversation-styles.md).
export const CONVERSATION_STYLES = [
  'guided',
  'listening',
  'comforting',
] as const;
export type ConversationStyle = (typeof CONVERSATION_STYLES)[number];
export type TurnBody = {
  expected_revision: number;
  message: Payload;
  memory_entity_refs: Payload['entity_refs'];
  use_memory: boolean;
};
export type Outbox = {
  body: TurnBody;
  bindings: Record<string, Binding>;
  response?: Record<string, unknown>;
};
export type ChatSession = {
  generalizationVersion?: string;
  diaries?: Record<string, Record<string, Binding>>;
  // 없으면 guided. 이 필드가 생기기 전에 저장된 세션도 guided로 읽는다.
  style?: ConversationStyle;
  revision: number;
  status: 'active' | 'closed';
  bindings: Record<string, Binding>;
  outbox: Record<string, Outbox>;
  close?: { request_id: string; expected_revision: number };
};
export type ChatState = {
  registryId: string;
  servers: Record<
    string,
    {
      creations: Record<string, string>;
      sessions: Record<string, ChatSession>;
      generalizationRegistries?: Record<string, string>;
      generalizationCache?: Record<
        string,
        { source: string; version: string; message: Payload }
      >;
    }
  >;
};
