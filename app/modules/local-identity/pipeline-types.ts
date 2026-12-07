import type { ChatState } from './conversation-types.ts';
import type { Candidate, EntityType, LinkBundle, LinkPlan } from './types.ts';

export type PrivacyType = EntityType | 'PHONE' | 'EMAIL';
export type Span = {
  type: PrivacyType;
  surface: string;
  start: number;
  end: number;
};
export type ReviewedSpans = { reviewOf: string; reviewed: Span[] };
export type Alias = {
  surface: string;
  source: 'model_predicted' | 'user_confirmed';
};
export type Entity = {
  id: string;
  type: PrivacyType;
  canonical: string;
  token: string;
  label: string;
  status: 'provisional' | 'confirmed';
  aliases: Alias[];
  observations: {
    requestId: string;
    sessionId: string;
    mentionId: string;
    surface: string;
    context: string;
    evidence: string;
    source: 'model_predicted' | 'user_confirmed' | 'rule';
  }[];
};
export type Payload = {
  schema_version: '2.0';
  policy_version: 'pii-v4';
  request_id: string;
  masked_text: string;
  entity_refs: { type: PrivacyType; token: string }[];
  active_types: PrivacyType[];
};
export type PersonLink = {
  left: string;
  right: string;
  evidence: string;
  mentionIds: string[];
};
export type Prepared = {
  protectedAliasIds?: string[];
  personLinks?: PersonLink[];
  userStatement?: boolean;
  spanSource?: 'auto-v1' | 'reviewed-v1' | 'legacy-checked-v1';
  requestId: string;
  sessionId: string;
  scope: string;
  inputKey: string;
  entityRevision: number;
  text: string;
  spans: (Span & { mentionId: string })[];
  bundle: LinkBundle;
  plans: LinkPlan[];
  modelIdentity: string;
  encoderIdentity: string;
};
export type Confirmation = {
  mentionId: string;
  action: 'existing' | 'new';
  entityId?: string;
  newGroup?: string;
  canonical?: string;
  label?: string;
};
export type Finalized = {
  payload: Payload;
  confirmationKey: string;
  snapshot: {
    mentionId: string;
    entityId: string;
    token: string;
    surface: string;
  }[];
};
export type RequestRecord = { prepared: Prepared; finalized?: Finalized };
export type RecoveredNames = {
  authority: string;
  server: string;
  registryId: string;
  sessionId: string;
  names: Record<string, string>;
};
export type MemoryState = {
  version: 1;
  observationContextVersion?: 2;
  entityRevision: number;
  conversation?: ChatState;
  entities: Entity[];
  counters: Partial<Record<PrivacyType, number>>;
  requests: RequestRecord[];
  recoveredNames?: RecoveredNames[];
  personLinks?: (PersonLink & { requestId: string })[];
};
export interface MemoryStorage {
  read(scope: string): Promise<{ revision: number; state: MemoryState }>;
  // Compare and swap is one SQLite transaction. False means another writer won.
  compareAndSwap(
    scope: string,
    revision: number,
    state: MemoryState,
  ): Promise<boolean>;
  vector(scope: string, key: string): Promise<number[] | null>;
  cacheVector(scope: string, key: string, vector: number[]): Promise<void>;
}
export interface BackgroundRuntime {
  encoderIdentity: string;
  modelIdentity: string;
  detectEntities(text: string): Promise<Span[]>;
  hash(value: string): Promise<string>;
  uuid(): string;
  embed(text: string, query: boolean): Promise<number[]>;
  decide(bundle: LinkBundle, previousTurn?: string): Promise<LinkPlan[]>;
  identifySamePeople?(
    bundle: LinkBundle,
    historical?: Candidate[],
  ): Promise<PersonLink[]>;
}

export function emptyMemory(): MemoryState {
  return {
    version: 1,
    observationContextVersion: 2,
    entityRevision: 0,
    entities: [],
    counters: {},
    requests: [],
  };
}
