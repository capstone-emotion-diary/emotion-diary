import type { LinkBundle, LinkMention } from './types.ts';

type Action = 'existing' | 'mention' | 'new' | 'hold';
type Choice = [Action, string | number, number[], string];

function candidateLabel(canonical: string, rank: number) {
  return Array.from(canonical).slice(0, 24).join('') + '#' + rank;
}

export function compactInput(bundle: LinkBundle) {
  const people: unknown[][] = [];
  const quotes: string[] = [];
  const profiles = new Map<string, number>();
  const evidence = new Map<string, number>();
  const mentions = bundle.mentions.map((mention) => ({
    ...mention,
    candidates: mention.candidates.map((c, index) => {
      const row = [
        c.entity_id,
        c.canonical,
        c.label ?? '',
        c.status ?? '',
        c.aliases ?? [],
      ];
      const key = JSON.stringify(row);
      if (!profiles.has(key)) profiles.set(key, people.push(row));
      const excerpts = (c.contexts ?? []).map((quote) => {
        if (!evidence.has(quote)) evidence.set(quote, quotes.push(quote));
        return evidence.get(quote)!;
      });
      return [
        candidateLabel(c.canonical, index + 1) +
          (c.label ? ' · ' + c.label : ''),
        `P${profiles.get(key)}`,
        excerpts,
        Boolean(c.recent_in_session),
        Boolean(c.alias_match),
        c.semantic_similarity ?? null,
      ];
    }),
  }));
  return { text: bundle.text, people, quotes, mentions };
}

function proofSpans(text: string[], m: LinkMention) {
  const options: [number, number][] = [
    [m.start, m.end],
    [Math.max(0, m.start - 60), Math.min(text.length, m.end + 60)],
    [0, text.length],
  ];
  const proofs = new Map<number, [number, number]>();
  for (const [index, [start, end]] of options.entries()) {
    if (
      end > start &&
      end - start <= 160 &&
      !Array.from(proofs.values()).some(([a, b]) => a === start && b === end)
    )
      proofs.set(index + 1, [start, end]);
  }
  if (!proofs.size) proofs.set(1, [m.start, m.start + 160]);
  return proofs;
}

const reference = /^(?:그\s+사람|이\s+사람|걔|그녀|그분|우리\s+팀장|엄마)$/u;

function choices(bundle: LinkBundle, i: number, proofKeys: number[]) {
  const m = bundle.mentions[i];
  const choices: Choice[] = m.candidates.map((candidate, j) => [
    'existing',
    candidateLabel(candidate.canonical, j + 1),
    proofKeys,
    candidate.entity_id,
  ]);
  bundle.mentions.slice(0, i).forEach((p, j) => {
    if (p.type === m.type)
      choices.push(['mention', j + 1, proofKeys, p.mention_id]);
  });
  if (m.type === 'PERSON' || !reference.test(m.surface))
    choices.push(['new', 0, proofKeys, '']);
  if (m.type !== 'PERSON') choices.push(['hold', 0, [0], '']);
  return choices;
}

export function compactGrammar(bundle: LinkBundle) {
  const text = Array.from(bundle.text);
  const rules = bundle.mentions.map((m, i) => {
    const branches = choices(bundle, i, [...proofSpans(text, m).keys()]).map(
      ([action, target, proofs]) => {
        const prefix = JSON.stringify(
          JSON.stringify([action, target]).slice(0, -1) + ',',
        );
        return (
          prefix +
          ' (' +
          proofs.map((p) => JSON.stringify(String(p))).join(' | ') +
          ') "]"'
        );
      },
    );
    return 'd' + i + ' ::= ' + branches.join(' | ');
  });
  const body = rules.map((_, i) => 'd' + i).join(' "," ');
  return 'root ::= "[" ' + body + ' "]"\n' + rules.join('\n') + '\n';
}

export function expandDecisions(value: unknown, bundle: LinkBundle) {
  if (!Array.isArray(value) || value.length !== bundle.mentions.length)
    throw new Error('invalid_link_coverage');
  const text = Array.from(bundle.text);
  const actions = {
    existing: 'link_existing',
    mention: 'link_mention',
    new: 'create_new',
    hold: 'unresolved',
  };
  const decisions = bundle.mentions.map((m, i) => {
    const row: unknown = value[i];
    if (!Array.isArray(row) || row.length !== 3)
      throw new Error('invalid_link_decision');
    const proofs = proofSpans(text, m);
    const choice = choices(bundle, i, [...proofs.keys()]).find(
      ([action, target, allowed]) =>
        row[0] === action && row[1] === target && allowed.includes(row[2]),
    );
    if (!choice) throw new Error('invalid_link_decision');
    const [action, , , targetId] = choice;
    const span = proofs.get(row[2]);
    return {
      mention_id: m.mention_id,
      action: actions[action],
      target: targetId,
      evidence: span ? text.slice(...span).join('') : '',
    };
  });
  return { decisions };
}
