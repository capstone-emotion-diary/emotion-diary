export type EntityType = 'PERSON' | 'ORGANIZATION';

export type Candidate = {
  entity_id: string;
  type?: EntityType;
  canonical: string;
  label?: string;
  aliases?: string[];
  contexts?: string[];
  status?: string;
  semantic_similarity?: number;
  recent_in_session?: boolean;
  alias_match?: boolean;
};

export type LinkMention = {
  mention_id: string;
  type: EntityType;
  surface: string;
  start: number;
  end: number;
  candidates: Candidate[];
  alias_overflow: boolean;
};

export type LinkBundle = { text: string; mentions: LinkMention[] };

export type LinkPlan = {
  mentionId: string;
  requiresAliasReview?: true;
  antecedentId?: string;
  contextVerified?: boolean;
  action: 'existing' | 'new' | 'unresolved';
  entityId?: string;
  newGroup?: string;
  canonical?: string;
  evidence: string;
};
