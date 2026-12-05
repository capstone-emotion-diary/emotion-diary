import type { MemoryState, Span } from './pipeline-types.ts';

const dependent =
  /^(?:그건|그게|그분|그때|그 사람|걔|하지만|다만|실은)|아니라|잘못 말/u;

// Source ranges are half-open UTF-16 offsets for String.slice. Mention spans
// are Unicode code points and must be converted before locating the sentence.
export type SourceRange = { text: string; start: number; end: number };

// Keep provenance alongside hydrated observations and candidate quote arrays.
// Model inputs and UI objects retain their original string-only contract.
const origins = new WeakMap<object, Map<string, SourceRange>>();

export function rememberRange(parent: object, key: string, range: SourceRange) {
  const fields = origins.get(parent) ?? new Map<string, SourceRange>();
  fields.set(key, range);
  origins.set(parent, fields);
}

export function rememberedRange(parent: object, key: string) {
  return origins.get(parent)?.get(key);
}

export function observationRange(
  text: string,
  span: Pick<Span, 'start' | 'end'>,
) {
  const points = Array.from(text);
  const start = points.slice(0, span.start).join('').length;
  const end = start + points.slice(span.start, span.end).join('').length;
  const spans: [number, number][] = [];
  let left = 0;
  for (const boundary of text.matchAll(
    /“[^”]*”|‘[^’]*’|"[^"\n]*"|'[^'\n]*'|[.!?。！？](\s+)|(\n+)/gu,
  )) {
    const gap = boundary[1] ?? boundary[2];
    if (!gap) continue;
    const next = boundary.index + boundary[0].length;
    spans.push([left, next - gap.length]);
    left = next;
  }
  spans.push([left, text.length]);
  const i = spans.findIndex(([a, b]) => a <= start && start < end && end <= b);
  if (i < 0) return;
  let first = i;
  while (first && dependent.test(text.slice(...spans[first]).trim())) first--;
  const a = spans[first][0];
  let b = spans[i][1];
  for (const [nextStart, nextEnd] of spans.slice(i + 1)) {
    if (!dependent.test(text.slice(nextStart, nextEnd).trim())) break;
    b = nextEnd;
  }
  const section = text.slice(a, b);
  const excerpt = section.trim();
  if (!excerpt || Array.from(excerpt).length > 200) return;
  const offset = a + section.length - section.trimStart().length;
  return { text, start: offset, end: offset + excerpt.length };
}

export function observationContext(
  text: string,
  span: Pick<Span, 'start' | 'end'>,
) {
  const range = observationRange(text, span);
  return range ? text.slice(range.start, range.end) : '';
}

function wordPairs(text: string) {
  const pairs = new Set<string>();
  for (const word of text
    .normalize('NFKC')
    .toLowerCase()
    .match(/[\p{L}\p{N}]+/gu) ?? []) {
    const chars = Array.from(word);
    for (let i = 1; i < chars.length; i++) pairs.add(chars[i - 1] + chars[i]);
  }
  return pairs;
}

export function relevantContexts(contexts: string[], query: string) {
  const cues = wordPairs(query);
  const ranked = [...new Set(contexts.filter(Boolean))]
    .map((text) => ({
      text,
      score: [...wordPairs(text)].filter((pair) => cues.has(pair)).length,
    }))
    .sort((a, b) => b.score - a.score);
  const selected: string[] = [];
  let remaining = 200;
  for (const { text } of ranked) {
    const length = Array.from(text).length;
    if (length <= remaining) {
      selected.push(text);
      remaining -= length;
      if (selected.length === 2) break;
    }
  }
  return selected;
}

export function candidateContexts(
  observations: MemoryState['entities'][number]['observations'],
  query: string,
) {
  const texts = observations.map((o) => o.context);
  const selected = relevantContexts(texts, query);
  selected.forEach((quote, index) => {
    const observation = observations[texts.indexOf(quote)];
    const range = rememberedRange(observation, 'context');
    if (range) rememberRange(selected, String(index), range);
  });
  return selected;
}

export function upgradeObservations(state: MemoryState) {
  if (state.observationContextVersion === 2) return;
  const requests = new Map(
    state.requests.map(({ prepared }) => [prepared.requestId, prepared]),
  );
  for (const entity of state.entities) {
    for (const observation of entity.observations) {
      const p = requests.get(observation.requestId);
      const span = p?.spans.find((s) => s.mentionId === observation.mentionId);
      observation.context = p && span ? observationContext(p.text, span) : '';
    }
  }
  state.observationContextVersion = 2;
}
