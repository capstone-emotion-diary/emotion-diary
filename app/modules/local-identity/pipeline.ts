import {
  personGroups,
  identityStatements,
  searchableEntities,
} from './person-memory.ts';
import type { LinkBundle, LinkMention, LinkPlan } from './types.ts';
import { validateBundle } from './validation.ts';
import {
  personReference as reference,
  resolvePersonPlans,
} from './person-context.ts';
import { candidateContexts, observationContext } from './observations.ts';
import type {
  BackgroundRuntime,
  Confirmation,
  Entity,
  Finalized,
  MemoryState,
  MemoryStorage,
  Payload,
  Prepared,
  PrivacyType,
  ReviewedSpans,
  Span,
} from './pipeline-types.ts';

const types: PrivacyType[] = ['PERSON', 'ORGANIZATION', 'PHONE', 'EMAIL'];
const prefixes = {
  PERSON: 'PERSON',
  ORGANIZATION: 'ORG',
  PHONE: 'PHONE',
  EMAIL: 'EMAIL',
};
const marker = /\[(?:PERSON|ORG|PHONE|EMAIL)_/i;
const tokenPattern = /\[(PERSON|ORG|PHONE|EMAIL)_[0-9]{3,}\]/g;
const emailPattern =
  /[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}/g;
const phonePattern =
  /(?<![0-9A-Za-z_+])(?:\+82[ -]?10[ -]?[0-9]{4}[ -]?[0-9]{4}|0(?:2|[3-6][1-5]|70|1[016789])(?: ?[-.] ?| )?[0-9]{3,4}(?: ?[-.] ?| )?[0-9]{4})(?![0-9])/g;
const aliasKey = (s: string) =>
  s.normalize('NFKC').toLowerCase().replace(/\s+/gu, ' ').trim();
const pointLength = (s: string) => Array.from(s).length;

function id(value: string) {
  if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/.test(value))
    throw new Error('invalid_id');
}
export function stableJson(value: unknown): string {
  return JSON.stringify(value, (_, item: unknown) => {
    if (item && typeof item === 'object' && !Array.isArray(item)) {
      return Object.fromEntries(
        Object.entries(item).sort(([a], [b]) => a.localeCompare(b, 'en')),
      );
    }
    return item;
  });
}
function normalized(kind: PrivacyType, surface: string): string {
  if (kind === 'PHONE') return surface.replace(/[ .-]/g, '');
  if (kind === 'EMAIL') {
    const at = surface.lastIndexOf('@');
    return surface.slice(0, at) + surface.slice(at).toLowerCase();
  }
  return surface;
}
function unit(vector: number[]): number[] {
  if (
    !vector.length ||
    vector.length > 8192 ||
    vector.some((v) => !Number.isFinite(v))
  )
    throw new Error('invalid_link_embedding');
  const norm = Math.hypot(...vector);
  if (!norm || !Number.isFinite(norm))
    throw new Error('invalid_link_embedding');
  return vector.map((v) => v / norm);
}
export function contactSpans(text: string): Span[] {
  const result: Span[] = [];
  for (const [kind, pattern] of [
    ['EMAIL', emailPattern],
    ['PHONE', phonePattern],
  ] as const) {
    for (const match of text.matchAll(pattern)) {
      const start = pointLength(text.slice(0, match.index));
      const end = start + pointLength(match[0]);
      if (!result.some((s) => s.start <= start && end <= s.end))
        result.push({ type: kind, surface: match[0], start, end });
    }
  }
  return result;
}
export function assertMaskedContacts(text: string): void {
  if (contactSpans(text).length) throw new Error('unmasked_contact');
}
function validateInput(text: string) {
  if (!text || pointLength(text) > 2200 || marker.test(text))
    throw new Error('invalid_pipeline_text');
}
function confirmedNames(entities: Entity[]) {
  const byType = new Map<string, Set<string>>();
  const names = new Map<
    string,
    { type: 'PERSON' | 'ORGANIZATION'; surface: string }
  >();
  for (const entity of entities) {
    if (
      entity.status !== 'confirmed' ||
      (entity.type !== 'PERSON' && entity.type !== 'ORGANIZATION')
    )
      continue;
    for (const surface of [
      entity.canonical,
      ...entity.aliases
        .filter((a) => a.source === 'user_confirmed')
        .map((a) => a.surface),
    ]) {
      if (!surface || (entity.type === 'PERSON' && reference.test(surface)))
        continue;
      const key = entity.type + ':' + aliasKey(surface);
      const ids = byType.get(key) ?? new Set<string>();
      ids.add(entity.id);
      byType.set(key, ids);
      names.set(entity.type + ':' + surface, { type: entity.type, surface });
    }
  }
  return {
    byType,
    names: [...names.values()].sort(
      (a, b) => pointLength(b.surface) - pointLength(a.surface),
    ),
  };
}
function includeKnownNames(
  text: string,
  spans: Span[],
  detected: Span[],
  names: ReturnType<typeof confirmedNames>['names'],
) {
  const expanded = new Set<Span>();
  for (const { type, surface } of names) {
    for (
      let at = text.indexOf(surface);
      at !== -1;
      at = text.indexOf(surface, at + surface.length)
    ) {
      const start = pointLength(text.slice(0, at));
      const end = start + pointLength(surface);
      const overlaps = spans.filter((s) => start < s.end && s.start < end);
      if (overlaps.length) {
        const hit = overlaps[0];
        if (overlaps.length === 1 && !expanded.has(hit)) {
          if (hit.start <= start && end <= hit.end) continue;
          if (
            start <= hit.start &&
            hit.end <= end &&
            hit.type === type &&
            detected.includes(hit)
          ) {
            // Check the detector's original offsets before replacing its span.
            verifiedSpans(text, [hit]);
            const full = { type, surface, start, end };
            spans[spans.indexOf(hit)] = full;
            expanded.add(full);
            continue;
          }
        }
        throw new Error('alias_overlap_requires_review');
      }
      spans.push({ type, surface, start, end });
    }
  }
  return new Set([...expanded].map((span) => span.start));
}
export function verifiedSpans(
  text: string,
  supplied: Span[],
): Prepared['spans'] {
  validateInput(text);
  const spans = [...supplied];
  for (const rule of contactSpans(text)) {
    const overlaps = spans.filter(
      (s) => s.start < rule.end && rule.start < s.end,
    );
    if (
      overlaps.length &&
      !overlaps.every(
        (s) =>
          s.type === rule.type && s.start === rule.start && s.end === rule.end,
      )
    )
      throw new Error('contact_span_conflict');
    if (!overlaps.length) spans.push(rule);
  }
  const references =
    /(?<![가-힣A-Za-z0-9_])(?:그\s+사람|이\s+사람|걔|그녀|그분|우리\s+팀장|엄마)(?=$|[\s,.!?。！？]|(?:은|는|이|가|을|를|와|과|랑|에게|한테|도|의|께|이라고|이랑)(?=$|[\s,.!?]))/gu;
  for (const m of text.matchAll(references)) {
    const start = pointLength(text.slice(0, m.index));
    const end = start + pointLength(m[0]);
    if (!spans.some((s) => s.start < end && start < s.end))
      spans.push({ type: 'PERSON', surface: m[0], start, end });
  }
  const points = Array.from(text);
  let end = 0;
  return spans
    .sort((a, b) => a.start - b.start || a.end - b.end)
    .map((s, i) => {
      if (
        !types.includes(s.type) ||
        !Number.isInteger(s.start) ||
        !Number.isInteger(s.end) ||
        s.start < end ||
        s.end <= s.start ||
        s.end > points.length ||
        points.slice(s.start, s.end).join('') !== s.surface
      )
        throw new Error('invalid_pipeline_span');
      end = s.end;
      return { ...s, mentionId: `m${i + 1}` };
    });
}

function upgradePendingPersonPlans(record: MemoryState['requests'][number]) {
  const { prepared, finalized } = record;
  if (
    !finalized &&
    prepared.plans.some(
      (p, i) =>
        p.action === 'unresolved' &&
        prepared.bundle.mentions[i].type === 'PERSON',
    )
  ) {
    for (const [i, plan] of prepared.plans.entries()) {
      if (
        plan.requiresAliasReview &&
        prepared.bundle.mentions[i].type === 'PERSON'
      ) {
        (prepared.protectedAliasIds ??= []).push(plan.mentionId);
        delete plan.requiresAliasReview;
      }
    }
    prepared.plans = resolvePersonPlans(prepared.bundle, prepared.plans);
  }
  return prepared;
}

export class BackgroundPipeline {
  private storage: MemoryStorage;
  private runtime: BackgroundRuntime;
  private topK: number;
  constructor(storage: MemoryStorage, runtime: BackgroundRuntime, topK = 5) {
    this.storage = storage;
    this.runtime = runtime;
    this.topK = topK;
    if (!Number.isInteger(topK) || topK < 1 || topK > 10)
      throw new Error('invalid_link_top_k');
  }

  private async mutate<T>(
    scope: string,
    change: (state: MemoryState) => T | Promise<T>,
  ): Promise<T> {
    id(scope);
    for (let attempt = 0; attempt < 4; attempt++) {
      const { revision, state } = await this.storage.read(scope);
      const result = await change(state);
      if (await this.storage.compareAndSwap(scope, revision, state))
        return result;
    }
    throw new Error('identity_memory_busy');
  }

  private async vector(scope: string, text: string, query: boolean) {
    const key = await this.runtime.hash(
      stableJson([scope, this.runtime.encoderIdentity, query, text]),
    );
    const cached = await this.storage.vector(scope, key);
    if (cached) return unit(cached);
    const vector = unit(await this.runtime.embed(text, query));
    await this.storage.cacheVector(scope, key, vector);
    return vector;
  }

  private async candidates(
    scope: string,
    profiles: Entity[],
    span: Span,
    text: string,
    sessionId: string,
  ) {
    const entities = profiles.filter((e) => e.type === span.type);
    if (!entities.length) return { candidates: [], alias_overflow: false };
    const context = observationContext(text, span);
    const q = await this.vector(
      scope,
      `이름: ${span.surface}. 문맥: ${context}`,
      true,
    );
    const ranked = [];
    for (const e of entities) {
      const aliases = e.aliases.map((a) => a.surface).sort();
      const recent = e.observations.slice(-2).reverse();
      const query = reference.test(span.surface) ? '' : context;
      const observations = query ? [...e.observations].reverse() : recent;
      const contexts = candidateContexts(observations, query);
      const document = `이름: ${e.canonical}. 설명: ${Array.from(e.label).slice(0, 80).join('')}. 별칭: ${aliases.slice(0, 4).join(' / ')}`;
      let similarity = -Infinity;
      for (const excerpt of contexts.length ? contexts : ['']) {
        const v = await this.vector(
          scope,
          `${document}. 관찰 문맥: ${excerpt}`,
          false,
        );
        if (v.length !== q.length)
          throw new Error('link_embedding_dimension_changed');
        similarity = Math.max(
          similarity,
          q.reduce((s, a, i) => s + a * v[i], 0),
        );
      }
      ranked.push({
        entity_id: e.id,
        canonical: e.canonical,
        label: Array.from(e.label).slice(0, 80).join(''),
        type: span.type as LinkMention['type'],
        aliases: aliases.slice(0, 4),
        contexts,
        status: e.status,
        recent_in_session: recent.some((o) => o.sessionId === sessionId),
        alias_match:
          !(span.type === 'PERSON' && reference.test(span.surface)) &&
          [e.canonical, ...aliases].some(
            (s) => aliasKey(s) === aliasKey(span.surface),
          ),
        semantic_similarity: similarity,
      });
    }
    ranked.sort(
      (a, b) =>
        b.semantic_similarity - a.semantic_similarity ||
        a.entity_id.localeCompare(b.entity_id),
    );
    const exact = ranked.filter((c) => c.alias_match);
    return {
      candidates: [...exact, ...ranked.filter((c) => !c.alias_match)].slice(
        0,
        this.topK,
      ),
      alias_overflow: exact.length > this.topK,
    };
  }

  private async automaticSpans(
    text: string,
    names: ReturnType<typeof confirmedNames>['names'],
  ) {
    if (!this.runtime.detectEntities)
      throw new Error('entity_detector_unavailable');
    const contacts = contactSpans(text);
    const view = Array.from(text);
    for (const { start, end } of contacts) view.fill(' ', start, end);
    const detected = await this.runtime.detectEntities(view.join(''));
    if (
      !Array.isArray(detected) ||
      detected.some(
        (s) => !s || (s.type !== 'PERSON' && s.type !== 'ORGANIZATION'),
      )
    )
      throw new Error('invalid_detector_result');
    const combined = [...detected, ...contacts];
    const expanded = includeKnownNames(text, combined, detected, names);
    return { spans: verifiedSpans(text, combined), detected, expanded };
  }

  /** Recheck generated prose locally. The model only received placeholders. */
  async assertGeneralizedEntities(
    input: string,
    output: string,
    entities: Entity[],
    spans: Span[],
  ) {
    if (input === output) return;
    // Match aliases outside placeholders only. A separator prevents joining
    // fragments on opposite sides of a token into a spurious name.
    const plain = aliasKey(output.replace(tokenPattern, '\0'));
    const known = (surface: string) => {
      const normalized = aliasKey(surface);
      return normalized.length > 0 && plain.includes(normalized);
    };
    if (
      spans.some(
        (s) =>
          (s.type === 'PERSON' || s.type === 'ORGANIZATION') &&
          known(s.surface),
      ) ||
      entities.some(
        (e) =>
          (e.type === 'PERSON' || e.type === 'ORGANIZATION') &&
          (known(e.canonical) || e.aliases.some((a) => known(a.surface))),
      )
    )
      throw new Error('generalization_unmasked_entity');
    if (!this.runtime.detectEntities)
      throw new Error('entity_detector_unavailable');
    const view = output.replace(tokenPattern, (token) =>
      ' '.repeat(token.length),
    );
    const detected = await this.runtime.detectEntities(view);
    if (!Array.isArray(detected)) throw new Error('invalid_detector_result');
    if (detected.length) throw new Error('generalization_unmasked_entity');
  }

  async checkLegacyPreparation(prepared: Prepared, entities: Entity[]) {
    if (prepared.spanSource) return;
    const { spans: current } = await this.automaticSpans(
      prepared.text,
      confirmedNames(entities).names,
    );
    if (
      current.some(
        (s) =>
          !prepared.spans.some(
            (old) => old.start <= s.start && s.end <= old.end,
          ),
      )
    ) {
      throw new Error('legacy_masking_requires_new_request');
    }
    prepared.spanSource = 'legacy-checked-v1';
  }

  async prepare(
    scope: string,
    requestId: string,
    sessionId: string,
    text: string,
    supplied?: Span[] | ReviewedSpans,
    userStatement = false,
    previousTurn?: string,
  ): Promise<Prepared> {
    [scope, requestId, sessionId].forEach(id);
    validateInput(text);
    // Existing callers use [] for automatic detection. An explicit review can
    // remove the last false positive. Contact rules still apply in both cases.
    const explicitReview = supplied !== undefined && !Array.isArray(supplied);
    const reviewedSpans = explicitReview
      ? verifiedSpans(text, supplied.reviewed)
      : supplied?.length
        ? verifiedSpans(text, supplied)
        : undefined;
    const inputKey = await this.runtime.hash(
      stableJson([
        scope,
        requestId,
        sessionId,
        text,
        explicitReview
          ? { reviewOf: supplied.reviewOf, spans: reviewedSpans }
          : (reviewedSpans ?? 'auto-koelectra-fp32-v1'),
        this.topK,
        this.runtime.modelIdentity,
        this.runtime.encoderIdentity,
        ...(userStatement ? ['user-statement'] : []),
      ]),
    );
    const { state } = await this.storage.read(scope);
    const previous = state.requests.find(
      (r) => r.prepared.requestId === requestId,
    );
    if (previous) {
      if (previous.prepared.inputKey !== inputKey)
        throw new Error('request_id_conflict');
      return upgradePendingPersonPlans(previous);
    }
    let originalStatement = userStatement ? text : undefined;
    const reviewedAliasStarts = new Set<number>();
    if (explicitReview) {
      const original = state.requests.find(
        (row) => row.prepared.requestId === supplied.reviewOf,
      );
      if (
        original?.prepared.spanSource !== 'auto-v1' ||
        original.prepared.sessionId !== sessionId ||
        original.finalized ||
        supplied.reviewOf === requestId
      )
        throw new Error('invalid_review_source');
      if (original.prepared.userStatement)
        originalStatement = original.prepared.text;
      for (const plan of original.prepared.plans) {
        if (
          !plan.requiresAliasReview &&
          !original.prepared.protectedAliasIds?.includes(plan.mentionId)
        )
          continue;
        const span = original.prepared.spans.find(
          (s) => s.mentionId === plan.mentionId,
        );
        if (!span) throw new Error('invalid_review_source');
        // A sensitive replacement elsewhere can shift all following offsets.
        // Every remaining occurrence must still be covered by a same-type chip.
        for (
          let at = text.indexOf(span.surface);
          at !== -1;
          at = text.indexOf(span.surface, at + span.surface.length)
        ) {
          const start = pointLength(text.slice(0, at));
          const end = start + pointLength(span.surface);
          const covering = reviewedSpans?.find(
            (s) => s.type === span.type && s.start <= start && s.end >= end,
          );
          if (!covering) throw new Error('required_mask_released');
          reviewedAliasStarts.add(covering.start);
        }
      }
      if (original.prepared.entityRevision !== state.entityRevision)
        throw new Error('stale_registry_prepare_new_request');
    }
    const profiles = searchableEntities(personGroups(state));
    const registry =
      !reviewedSpans || explicitReview ? confirmedNames(profiles) : undefined;
    const automatic =
      !reviewedSpans && registry
        ? await this.automaticSpans(text, registry.names)
        : undefined;
    const spans = reviewedSpans ?? automatic!.spans;
    const mentions: LinkMention[] = [];
    for (const s of spans) {
      if (s.type === 'PERSON' || s.type === 'ORGANIZATION')
        mentions.push({
          mention_id: s.mentionId,
          type: s.type,
          surface: s.surface,
          start: s.start,
          end: s.end,
          ...(await this.candidates(scope, profiles, s, text, sessionId)),
        });
    }
    const bundle: LinkBundle = { text, mentions };
    validateBundle(bundle);
    const aliasReview = new Set(
      mentions
        .filter(
          (m) =>
            automatic?.expanded.has(m.start) ||
            reviewedAliasStarts.has(m.start),
        )
        .map((m) => m.mention_id),
    );
    const collides = (m: LinkMention) =>
      (registry?.byType.get(m.type + ':' + aliasKey(m.surface))?.size ?? 0) > 1;
    const single = mentions.length === 1 ? mentions[0] : undefined;
    const earlyCollision =
      single &&
      collides(single) &&
      single.type !== 'PERSON' &&
      automatic?.detected.some(
        (s) =>
          s.type === single.type &&
          s.start === single.start &&
          s.end === single.end,
      );
    // Inference never holds a SQLite write transaction.
    let plans: LinkPlan[] = [];
    if (
      single &&
      single.type !== 'PERSON' &&
      (earlyCollision || aliasReview.has(single.mention_id))
    ) {
      plans = [
        { mentionId: single.mention_id, action: 'unresolved', evidence: '' },
      ];
    } else if (mentions.length) {
      plans = await this.runtime.decide(bundle, previousTurn);
    }
    if (registry && !earlyCollision) {
      const held = new Set<string>();
      for (const [index, plan] of plans.entries()) {
        const mention = mentions[index];
        const proposed = mention.candidates.find(
          (c) => c.entity_id === plan.entityId,
        );
        const conflictingName =
          mention.type === 'PERSON' &&
          plan.action === 'existing' &&
          !plan.antecedentId &&
          !reference.test(mention.surface) &&
          proposed &&
          !proposed.alias_match;
        const exactIds = registry.byType.get(
          mention.type + ':' + aliasKey(mention.surface),
        );
        const compared = mention.candidates.filter(
          (c) => c.alias_match && c.status === 'confirmed',
        );
        const verified =
          plan.contextVerified &&
          plan.entityId &&
          proposed?.alias_match &&
          exactIds &&
          compared.length === exactIds.size &&
          compared.every((c) => exactIds.has(c.entity_id));
        if (
          (collides(mention) &&
            !verified &&
            !(mention.type === 'PERSON' && plan.action === 'new')) ||
          conflictingName ||
          (plan.antecedentId && held.has(plan.antecedentId))
        ) {
          held.add(mention.mention_id);
          plans[index] = {
            mentionId: mention.mention_id,
            action: 'unresolved',
            evidence: plan.evidence,
            ...(plan.antecedentId ? { antecedentId: plan.antecedentId } : {}),
          };
        }
      }
    }
    for (const [i, plan] of plans.entries()) {
      if (
        aliasReview.has(plan.mentionId) ||
        (plan.antecedentId && aliasReview.has(plan.antecedentId))
      ) {
        aliasReview.add(plan.mentionId);
        if (mentions[i].type === 'PERSON') continue;
        plans[i] = {
          mentionId: plan.mentionId,
          action: 'unresolved',
          evidence: '',
          requiresAliasReview: true,
        };
      }
    }
    plans = resolvePersonPlans(bundle, plans);
    // A later clarification may refer to earlier events without repeating either name.
    const historyOnly =
      originalStatement &&
      !explicitReview &&
      !mentions.some((m) => m.type === 'PERSON') &&
      identityStatements(text).length > 0
        ? (
            await this.candidates(
              scope,
              profiles,
              {
                type: 'PERSON',
                surface: '그 사람',
                start: 0,
                end: Array.from(text).length,
              },
              text,
              sessionId,
            )
          ).candidates
        : [];
    const links =
      originalStatement && this.runtime.identifySamePeople
        ? (await this.runtime.identifySamePeople(bundle, historyOnly)).filter(
            (link) =>
              !link.mentionIds.some((id) => aliasReview.has(id)) &&
              identityStatements(originalStatement).some(
                (s) => s[0].trim() === link.evidence,
              ),
          )
        : [];
    for (const link of links) {
      const representative = profiles.find(
        (e) => e.id === link.left || e.id === link.right,
      );
      if (!representative) continue;
      for (const m of mentions) {
        if (!link.mentionIds.includes(m.mention_id)) continue;
        const candidate =
          m.candidates.find((c) => c.entity_id === representative.id) ??
          m.candidates.find(
            (c) => c.entity_id === link.left || c.entity_id === link.right,
          );
        if (candidate)
          plans[mentions.indexOf(m)] = {
            mentionId: m.mention_id,
            action: 'existing',
            entityId: candidate.entity_id,
            evidence: link.evidence,
          };
      }
    }
    const prepared: Prepared = {
      ...(originalStatement ? { userStatement: true } : {}),
      ...(links.length ? { personLinks: links } : {}),
      ...(aliasReview.size ? { protectedAliasIds: [...aliasReview] } : {}),
      spanSource: reviewedSpans ? 'reviewed-v1' : 'auto-v1',
      requestId,
      scope,
      sessionId,
      inputKey,
      entityRevision: state.entityRevision,
      text,
      spans,
      bundle,
      plans,
      modelIdentity: this.runtime.modelIdentity,
      encoderIdentity: this.runtime.encoderIdentity,
    };
    return this.mutate(scope, (current) => {
      const raced = current.requests.find(
        (r) => r.prepared.requestId === requestId,
      );
      if (raced) {
        if (raced.prepared.inputKey !== inputKey)
          throw new Error('request_id_conflict');
        return upgradePendingPersonPlans(raced);
      }
      if (current.entityRevision !== prepared.entityRevision)
        throw new Error('stale_registry_prepare_new_request');
      current.requests.push({ prepared });
      return prepared;
    });
  }

  async register(
    scope: string,
    type: LinkMention['type'],
    canonical: string,
    label = '',
    aliases: string[] = [],
  ): Promise<Entity> {
    this.checkName(type, canonical);
    if (pointLength(label) > 1000 || aliases.length > 100)
      throw new Error('invalid_registration');
    aliases.forEach((a) => this.checkName(type, a));
    return this.mutate(scope, (state) => {
      const entity = this.create(state, type, canonical, label, true);
      for (const surface of aliases)
        entity.aliases.push({ surface, source: 'user_confirmed' });
      state.entityRevision++;
      return entity;
    });
  }

  private checkName(type: PrivacyType, name: string, allowReference = false) {
    if (
      !types.includes(type) ||
      !name.trim() ||
      pointLength(name) > 1000 ||
      marker.test(name) ||
      (!allowReference &&
        (type === 'PERSON' || type === 'ORGANIZATION') &&
        reference.test(name))
    )
      throw new Error('invalid_entity_value');
  }

  private create(
    state: MemoryState,
    type: PrivacyType,
    canonical: string,
    label: string,
    confirmed: boolean,
    allowReference = false,
  ): Entity {
    this.checkName(type, canonical, allowReference);
    const count = (state.counters[type] ?? 0) + 1;
    state.counters[type] = count;
    const entity: Entity = {
      id: this.runtime.uuid(),
      type,
      canonical,
      token: `[${prefixes[type]}_${String(count).padStart(3, '0')}]`,
      label,
      status: confirmed ? 'confirmed' : 'provisional',
      aliases: [
        {
          surface: canonical,
          source: confirmed ? 'user_confirmed' : 'model_predicted',
        },
      ],
      observations: [],
    };
    state.entities.push(entity);
    return entity;
  }

  async finalize(
    scope: string,
    requestId: string,
    confirmation: Confirmation[] = [],
    previewOnly = false,
  ): Promise<Payload> {
    id(requestId);
    const confirmationKey = await this.runtime.hash(stableJson(confirmation));
    const resolve = async (state: MemoryState) => {
      const row = state.requests.find(
        (r) => r.prepared.requestId === requestId,
      );
      if (!row) throw new Error('request_not_prepared');
      await this.checkLegacyPreparation(row.prepared, state.entities);
      if (row.finalized) {
        if (
          confirmation.length &&
          row.finalized.confirmationKey !== confirmationKey
        )
          throw new Error('confirmation_conflict');
        assertMaskedContacts(row.finalized.payload.masked_text);
        return row.finalized.payload;
      }
      const p = upgradePendingPersonPlans(row);
      if (p.entityRevision !== state.entityRevision)
        throw new Error('stale_registry_prepare_new_request');
      const manual = new Map(confirmation.map((c) => [c.mentionId, c]));
      if (
        manual.size !== confirmation.length ||
        confirmation.some(
          (c) => !p.bundle.mentions.some((m) => m.mention_id === c.mentionId),
        )
      )
        throw new Error('invalid_confirmation');
      const groups = new Map<string, Entity>();
      const snapshot: Finalized['snapshot'] = [];
      const points = Array.from(p.text);
      for (const span of p.spans) {
        const override = manual.get(span.mentionId);
        const predicted = p.plans.find((v) => v.mentionId === span.mentionId);
        if (
          predicted?.requiresAliasReview &&
          override?.action === 'existing' &&
          !p.bundle.mentions
            .find((m) => m.mention_id === span.mentionId)
            ?.candidates.some((c) => c.entity_id === override.entityId)
        )
          throw new Error('link_target_not_in_candidates');
        const plan: LinkPlan | Confirmation | undefined = override ?? predicted;
        const contact = span.type === 'PHONE' || span.type === 'EMAIL';
        let entity: Entity | undefined;
        if (contact) {
          entity =
            state.entities.find(
              (e) =>
                e.type === span.type &&
                normalized(e.type, e.canonical) ===
                  normalized(span.type, span.surface),
            ) ?? this.create(state, span.type, span.surface, '', true);
        } else if (plan?.action === 'existing') {
          if (
            !override &&
            !p.bundle.mentions
              .find((m) => m.mention_id === span.mentionId)
              ?.candidates.some((c) => c.entity_id === plan.entityId) &&
            !p.plans.some(
              (v) =>
                v.entityId === plan.entityId && v.mentionId !== span.mentionId,
            )
          )
            throw new Error('link_target_not_in_candidates');
          entity = state.entities.find(
            (e) => e.id === plan.entityId && e.type === span.type,
          );
        } else if (plan?.action === 'new') {
          const group = plan.newGroup ?? span.mentionId;
          id(group);
          const key = `${span.type}:${group}`;
          const canonical = plan.canonical ?? span.surface;
          entity = groups.get(key);
          if (entity && plan.canonical && entity.canonical !== canonical)
            throw new Error('new_group_conflict');
          if (!entity) {
            entity = this.create(
              state,
              span.type,
              canonical,
              override?.label ?? '',
              Boolean(override),
              span.type === 'PERSON' &&
                (!override ||
                  Boolean(
                    predicted?.requiresAliasReview && !override.canonical,
                  )),
            );
            groups.set(key, entity);
          }
        }
        if (!entity) throw new Error('confirmation_required');
        const source = contact
          ? 'rule'
          : override
            ? 'user_confirmed'
            : 'model_predicted';
        if (override) {
          entity.status = 'confirmed';
        }
        if (!reference.test(span.surface)) {
          const alias = entity.aliases.find((a) => a.surface === span.surface);
          if (!alias)
            entity.aliases.push({
              surface: span.surface,
              source: override ? 'user_confirmed' : 'model_predicted',
            });
          else if (override) alias.source = 'user_confirmed';
        }
        entity.observations.push({
          requestId,
          sessionId: p.sessionId,
          mentionId: span.mentionId,
          surface: span.surface,
          context: observationContext(p.text, span),
          evidence:
            p.plans.find((v) => v.mentionId === span.mentionId)?.evidence ?? '',
          source,
        });
        snapshot.push({
          mentionId: span.mentionId,
          entityId: entity.id,
          token: entity.token,
          surface: span.surface,
        });
      }
      for (let i = p.spans.length - 1; i >= 0; i--)
        points.splice(
          p.spans[i].start,
          p.spans[i].end - p.spans[i].start,
          snapshot[i].token,
        );
      const masked = points.join('');
      assertMaskedContacts(masked);
      const tokens = [...new Set(masked.match(tokenPattern) ?? [])].sort();
      const payload: Payload = {
        schema_version: '2.0',
        policy_version: 'pii-v4',
        request_id: requestId,
        masked_text: masked,
        entity_refs: tokens.map((token) => ({
          type: state.entities.find((e) => e.token === token)!.type,
          token,
        })),
        active_types: [...types],
      };
      row.finalized = { payload, confirmationKey, snapshot };
      state.entityRevision++;
      return payload;
    };
    // Preview against a detached SQLite snapshot. Only approval commits identity changes.
    if (previewOnly) return resolve((await this.storage.read(scope)).state);
    return this.mutate(scope, resolve);
  }

  async roundtrip(scope: string, requestId: string): Promise<string> {
    const { state } = await this.storage.read(scope);
    const row = state.requests.find((r) => r.prepared.requestId === requestId);
    if (!row?.finalized) throw new Error('request_not_finalized');
    let index = 0;
    const text = row.finalized.payload.masked_text.replace(
      tokenPattern,
      (token) => {
        const mention = row.finalized!.snapshot[index++];
        if (!mention || mention.token !== token)
          throw new Error('roundtrip_token_order');
        return mention.surface;
      },
    );
    if (index !== row.finalized.snapshot.length || text !== row.prepared.text)
      throw new Error('roundtrip_mismatch');
    return text;
  }

  async restore(
    scope: string,
    text: string,
    allowedTokens: string[],
  ): Promise<string> {
    const { state } = await this.storage.read(scope);
    const allowed = new Set(allowedTokens);
    if (contactSpans(text).length)
      throw new Error('generated_unmasked_contact');
    if (marker.test(text.replace(tokenPattern, '')))
      throw new Error('malformed_token');
    return text.replace(tokenPattern, (token) => {
      const entity = state.entities.find((e) => e.token === token);
      if (!entity || !allowed.has(token))
        throw new Error('generated_token_not_allowed');
      return entity.canonical;
    });
  }
}

export type {
  BackgroundRuntime,
  Confirmation,
  Entity,
  MemoryState,
  MemoryStorage,
  Payload,
  Prepared,
  Span,
} from './pipeline-types.ts';
