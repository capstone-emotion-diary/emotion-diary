import type { Entity, Prepared } from './pipeline-types.ts';
import {
  canonicalRelation,
  containsRelation,
  extractRelation,
  withoutRelation,
} from './relation-text.ts';

// Keep the original registration description local. Only its current, searchable
// representation can change when the writer corrects a relationship.
function retrievalLabel(
  registeredLabel: string,
  facts: NonNullable<Entity['relationFacts']>,
) {
  const active = facts.filter((f) => f.active).map((f) => f.role);
  const parts = new Set(active);
  for (let part of registeredLabel.split(/[,;/·|\n]|\s+겸\s+/u)) {
    for (const fact of facts) {
      if (!fact.active) part = withoutRelation(part, fact.role);
    }
    part = part.trim();
    if (part && !parts.has(canonicalRelation(part) ?? part)) parts.add(part);
  }
  return [...parts].join(' · ');
}

function matchesSubject(entity: Entity, surface: string) {
  if (entity.type !== 'PERSON') return false;
  const name = surface.normalize('NFKC').toLowerCase();
  const spellings = [name];
  if (/^[가-힣]{2,4}이$/u.test(name)) spellings.push(name.slice(0, -1));
  const canonical = entity.canonical.normalize('NFKC').toLowerCase();
  return spellings.some(
    (s) =>
      s === canonical ||
      (/^[가-힣]{2}$/u.test(s) &&
        /^[가-힣]{3}$/u.test(canonical) &&
        canonical.endsWith(s)) ||
      entity.aliases.some(
        (a) =>
          a.source === 'user_confirmed' &&
          a.surface.normalize('NFKC').toLowerCase() === s,
      ),
  );
}

/** Return true when this raw assertion must stay out of candidate search. */
export function recordRelation(
  entity: Entity,
  registry: Entity[],
  prepared: Prepared,
  span: Prepared['spans'][number],
  manuallySelected: boolean,
) {
  const change = extractRelation(prepared.text, span.start, span.end);
  if (!change) return false;
  // A plausible semantic link alone is insufficient to change a persistent
  // profile. A reviewed selection or an unambiguous name must identify it.
  if (!manuallySelected) {
    if (!matchesSubject(entity, span.surface)) return true;
    if (registry.some((e) => e !== entity && matchesSubject(e, span.surface)))
      return true;
  }
  const facts = (entity.relationFacts ??= []);
  entity.registeredLabel ??= entity.label;
  let changed = false;
  for (const [role, active] of [
    [change.old, false],
    [change.new, true],
  ] as const) {
    if (!role) continue;
    const index = facts.findIndex((f) => f.role === role);
    if (facts[index]?.active === active) continue;
    if (index >= 0) facts.splice(index, 1);
    changed = true;
    facts.unshift({
      role,
      active,
      requestId: prepared.requestId,
      mentionId: span.mentionId,
    });
  }
  if (changed && change.old) {
    for (const o of entity.observations) {
      if (!o.supersededForRetrieval && containsRelation(o.context, change.old))
        o.supersededForRetrieval = true;
    }
  }
  if (changed) entity.label = retrievalLabel(entity.registeredLabel, facts);
  // A correction quotes both the obsolete and the current fact. Keep the
  // original observation for provenance, but do not embed it as a positive.
  return Boolean(change.old);
}
