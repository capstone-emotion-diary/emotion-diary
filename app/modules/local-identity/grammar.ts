import type { LinkBundle } from './types.ts';

/** IDs, coverage and evidence quotes are constrained; entity identity is not inferred here. */
export function decisionGrammar(bundle: LinkBundle): string {
  const literal = (s: string) => JSON.stringify(s);
  const string = (s: string) => literal(JSON.stringify(s));
  const rules: string[] = [];
  const points = Array.from(bundle.text);
  for (const [index, mention] of bundle.mentions.entries()) {
    let quotes = [
      ...new Set(
        [
          mention.surface,
          points
            .slice(Math.max(0, mention.start - 60), mention.end + 60)
            .join(''),
          bundle.text,
        ].filter(
          (q) => Array.from(q).length > 0 && Array.from(q).length <= 160,
        ),
      ),
    ];
    if (!quotes.length)
      quotes = [points.slice(mention.start, mention.start + 160).join('')];
    const evidence = `(${quotes.map(string).join(' | ')})`;
    const branches: string[] = [];
    const branch = (action: string, targets: string[], proof: string) => {
      if (!targets.length) return;
      const target = `(${targets.map(string).join(' | ')})`;
      branches.push(
        [
          string(action),
          literal(',"target":'),
          target,
          literal(',"evidence":'),
          proof,
          literal('}'),
        ].join(' '),
      );
    };
    branch(
      'link_existing',
      mention.candidates.map((c) => c.entity_id),
      evidence,
    );
    branch(
      'link_mention',
      bundle.mentions
        .slice(0, index)
        .filter((m) => m.type === mention.type)
        .map((m) => m.mention_id),
      evidence,
    );
    if (
      mention.type === 'PERSON' ||
      !/^(그\s+사람|이\s+사람|걔|그녀|그분|우리\s+팀장|엄마)$/.test(
        mention.surface,
      )
    )
      branch('create_new', [''], evidence);
    if (mention.type !== 'PERSON') branch('unresolved', [''], string(''));
    const prefix = literal(
      '{"mention_id":' + JSON.stringify(mention.mention_id) + ',"action":',
    );
    rules.push(`decision${index} ::= ${prefix} (${branches.join(' | ')})`);
  }
  const body = bundle.mentions
    .map((_, i) => `decision${i}`)
    .join(` ${literal(',')} `);
  return `root ::= ${literal('{"decisions":[')} ${body} ${literal(']}')}\n${rules.join('\n')}\n`;
}
