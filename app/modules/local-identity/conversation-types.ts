import type { Payload } from './pipeline-types.ts';
export type Binding = { entityId: string; canonical: string };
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
