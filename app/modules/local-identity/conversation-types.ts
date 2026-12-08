import type { Payload } from './pipeline-types.ts';
export type Binding = { entityId: string; canonical: string };
// 세션 생성 때 고르는 대화 방식. 서버 style 값과 같다(docs/conversation-styles.md).
export const CONVERSATION_STYLES = [
  'guided',
  'listening',
  'comforting',
] as const;
export type ConversationStyle = (typeof CONVERSATION_STYLES)[number];
export type StyleChange = {
  request_id: string;
  expected_revision: number;
  expected_style: ConversationStyle;
  style: ConversationStyle;
};
export type DiaryGenerationMode = 'user_excerpt' | 'ai_diary';
export type DiaryRestoredSpan = {
  start: number;
  end: number;
  type: Payload['entity_refs'][number]['type'];
  token: string;
};
export type DiaryResponse = {
  draft_id: string;
  draft_revision: number;
  source_revision: number;
  status: 'draft' | 'confirmed';
  entry_id: string | null;
  masked_text: string;
  allowed_entity_refs: Payload['entity_refs'];
  source_request_ids: string[];
  generation_mode: DiaryGenerationMode;
  restored_text: string;
  restored_spans: DiaryRestoredSpan[];
};
export type TurnBody = {
  expected_revision: number;
  message: Payload;
  memory_entity_refs: Payload['entity_refs'];
  use_memory: boolean;
  person_token_groups?: string[][];
};
export type Outbox = {
  // Local review data is kept off the wire.
  review?: import('../../src/conversation/sendCheck').SentContent;
  createdAt?: string;
  rejection?: string;
  body: TurnBody;
  bindings: Record<string, Binding>;
  response?: Record<string, unknown>;
};
export type ChatSession = {
  diaries?: Record<string, Record<string, Binding>>;
  confirmedDiary?: {
    entryId: string;
    sourceRevision: number;
    bindings: Record<string, Binding>;
    // Includes title-only names that are displayed in the archive but are not used for memory retrieval.
    displayBindings?: Record<string, Binding>;
  };
  createdAt?: string;
  // 없으면 guided. 이 필드가 생기기 전에 저장된 세션도 guided로 읽는다.
  style?: ConversationStyle;
  initialStyle?: ConversationStyle;
  pendingStyle?: StyleChange;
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
      pendingCreations?: Partial<Record<ConversationStyle, string>>;
      sessions: Record<string, ChatSession>;
    }
  >;
};
