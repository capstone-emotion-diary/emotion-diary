import type { MemoryState } from './pipeline-types.ts';
import {
  observationRange,
  rememberedRange,
  rememberRange,
  upgradeObservations,
  type SourceRange,
} from './observations.ts';

// Version 2 stores immutable originals in an account-local string table.
// A whole-text reference is ["$source", sourceId]. Excerpts also store
// startInclusive and endExclusive (UTF-16, the units used by String.slice).
// A literal array starting with "$source" uses null in the sourceId slot.
const tag = '$source';

function indexContexts(state: MemoryState) {
  const requests = new Map(
    state.requests.map((r) => [r.prepared?.requestId, r.prepared]),
  );
  const byEntity = new Map<string, Map<string, SourceRange | null>>();
  for (const entity of state.entities) {
    const quotes = new Map<string, SourceRange | null>();
    byEntity.set(entity.id, quotes);
    for (const o of entity.observations) {
      if (!o.context) continue;
      let range = rememberedRange(o, 'context');
      if (!range) {
        const p = requests.get(o.requestId);
        const span = p?.spans.find((s) => s.mentionId === o.mentionId);
        range = p && span ? observationRange(p.text, span) : undefined;
        // Older imported/incomplete histories may only have the saved excerpt.
        if (!range || range.text.slice(range.start, range.end) !== o.context)
          range = { text: o.context, start: 0, end: o.context.length };
        rememberRange(o, 'context', range);
      }
      const previous = quotes.get(o.context);
      if (previous === undefined) quotes.set(o.context, range);
      else if (
        previous &&
        (previous.text !== range.text ||
          previous.start !== range.start ||
          previous.end !== range.end)
      )
        quotes.set(o.context, null);
    }
  }
  // Old snapshots carried only strings. When the candidate's original
  // occurrence is ambiguous or missing, preserve the surviving quote itself.
  for (const row of state.requests) {
    for (const m of row.prepared?.bundle?.mentions ?? []) {
      for (const c of m.candidates) {
        c.contexts?.forEach((quote, i, contexts) => {
          const key = String(i);
          if (!quote || rememberedRange(contexts, key)) return;
          const range = byEntity.get(c.entity_id)?.get(quote) ?? {
            text: quote,
            start: 0,
            end: quote.length,
          };
          rememberRange(contexts, key, range);
        });
      }
    }
  }
}

export function serializeMemory(state: MemoryState) {
  indexContexts(state);
  const sources: string[] = [];
  const ids = new Map<string, number>();
  function sourceId(text: string) {
    const existing = ids.get(text);
    if (existing !== undefined) return existing;
    const id = sources.length;
    sources.push(text);
    ids.set(text, id);
    return id;
  }
  for (const { prepared } of state.requests) {
    if (prepared?.text) sourceId(prepared.text);
  }
  function encode(parent: object, key: string, value: unknown): unknown {
    if (typeof value === 'string') {
      const range = rememberedRange(parent, key);
      if (range && range.text.slice(range.start, range.end) === value)
        return [tag, sourceId(range.text), range.start, range.end];
      const id = ids.get(value);
      return id === undefined ? value : [tag, id];
    }
    if (Array.isArray(value)) {
      const items = value.map((item, i) => encode(value, String(i), item));
      return value[0] === tag ? [tag, null, ...items] : items;
    }
    if (value && typeof value === 'object')
      return Object.fromEntries(
        Object.entries(value).map(([k, v]) => [k, encode(value, k, v)]),
      );
    return value;
  }
  return JSON.stringify({ version: 2, state: encode({}, '', state), sources });
}

export function deserializeMemory(json: string): MemoryState {
  const stored = JSON.parse(json);
  if (stored.version === 1) {
    upgradeObservations(stored);
    indexContexts(stored);
    return stored;
  }
  if (stored.version !== 2 || !Array.isArray(stored.sources))
    throw new Error('unsupported_identity_memory_version');
  const sources: string[] = stored.sources;
  function restore(parent: object, key: string, value: unknown): unknown {
    if (Array.isArray(value) && value[0] === tag) {
      const [, id] = value;
      if (id === null) {
        value.splice(0, 2);
      } else {
        const text = sources[id];
        if (!Number.isInteger(id) || typeof text !== 'string')
          throw new Error('invalid_identity_source_range');
        if (value.length === 2) return text;
        const [, , start, end] = value;
        if (
          value.length !== 4 ||
          !Number.isInteger(start) ||
          !Number.isInteger(end) ||
          start < 0 ||
          end < start ||
          end > text.length
        )
          throw new Error('invalid_identity_source_range');
        rememberRange(parent, key, { text, start, end });
        return text.slice(start, end);
      }
    }
    if (value && typeof value === 'object') {
      const fields = value as Record<string, unknown>;
      for (const [k, v] of Object.entries(fields))
        fields[k] = restore(fields, k, v);
    }
    return value;
  }
  const state = restore({}, '', stored.state) as MemoryState;
  if (state.version !== 1)
    throw new Error('unsupported_identity_memory_version');
  upgradeObservations(state);
  return state;
}
