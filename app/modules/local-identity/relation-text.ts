import language from './relation-language.json' with { type: 'json' };

const normalize = (text: string) =>
  text.normalize('NFKC').trim().replace(/\s+/gu, ' ');
const forms = Object.entries(language.roles).flatMap(([name, aliases]) =>
  aliases.map((alias) => ({ name, alias })),
);
const canonical = new Map(
  forms.map(({ name, alias }) => [alias.replaceAll(' ', ''), name]),
);
// The expressions in the packaged vocabulary contain only Hangul and spaces.
const role =
  '(?:' +
  forms
    .sort((a, b) => b.alias.length - a.alias.length)
    .map(({ alias }) => alias.replaceAll(' ', '\\s*'))
    .join('|') +
  ')';
const fact = new RegExp(
  '(^|[^가-힣A-Za-z0-9])(' +
    role +
    ')(?=$|[^가-힣A-Za-z0-9]|[이가인임의도은는을를와과야였예랑한에만입])',
  'gu',
);
const whole = (pattern: string) => new RegExp('^(?:' + pattern + ')$', 'u');
const intro = whole(language.intro);
const topic = new RegExp('^' + language.subject, 'u');
const add = whole(language.owner + '(' + role + ')' + language.ending);
const replace = whole(
  language.owner +
    '(' +
    role +
    ')' +
    language.contrast +
    language.owner +
    '(' +
    role +
    ')' +
    language.ending,
);
const retract = whole(language.owner + '(' + role + ')' + language.negative);
const appositive = whole(
  language.intro + language.owner + '(' + role + ')\\s*',
);
const encounter = whole(language.encounter);
const qualifier = new RegExp(language.qualifier, 'u');
const selfCorrection = new RegExp(language.selfCorrection, 'u');
const boundary = /[.!?。！？;\n]/u;

export function canonicalRelation(text: string) {
  return canonical.get(normalize(text).replaceAll(' ', ''));
}

export function containsRelation(text: string, relation: string) {
  for (const match of text.matchAll(fact))
    if (canonicalRelation(match[2]) === relation) return true;
  return false;
}

export function withoutRelation(text: string, relation: string) {
  return text.replace(fact, (full, prefix, found) =>
    canonicalRelation(found) === relation ? prefix : full,
  );
}

/** Only finalized names may supply these code-point offsets. */
export function extractRelation(text: string, start: number, end: number) {
  const points = Array.from(text);
  if (!(0 <= start && start < end && end <= points.length)) return;
  const left = points.slice(0, start).join('');
  const right = points.slice(end).join('');
  if (
    ['"', "'"].some((mark) => (left.split(mark).length - 1) % 2) ||
    [
      ['“', '”'],
      ['‘', '’'],
      ['「', '」'],
      ['『', '』'],
    ].some(([open, close]) => left.lastIndexOf(open) > left.lastIndexOf(close))
  )
    return;
  const before = normalize(left.split(boundary).pop() ?? '');
  const stop = boundary.exec(right);
  const after = normalize(stop ? right.slice(0, stop.index) : right);
  const tail = stop ? right.slice(stop.index + 1) : '';
  if (stop && ('?？'.includes(stop[0]) || qualifier.test(tail))) return;
  if (/["'“”‘’「」『』]/u.test(before + after)) return;
  const repair = selfCorrection.exec(tail);
  if (repair) {
    if (!intro.test(before ? before + ' ' : '')) return;
    const subject = topic.exec(after);
    const original = subject && add.exec(after.slice(subject[0].length));
    const replacement = add.exec(
      normalize(tail.slice(repair[0].length)).replace(/[.!。！]+$/u, ''),
    );
    if (!original || !replacement) return;
    const old = canonicalRelation(original[1])!;
    const next = canonicalRelation(replacement[1])!;
    return old === next ? undefined : { old, new: next };
  }
  const prefixed = appositive.exec(before);
  if (prefixed && encounter.test(after))
    return { old: '', new: canonicalRelation(prefixed[1])! };
  if (!intro.test(before ? before + ' ' : '')) return;
  const particle = topic.exec(after);
  if (!particle) return;
  const statement = after.slice(particle[0].length);
  const corrected = replace.exec(statement);
  if (corrected) {
    const old = canonicalRelation(corrected[1])!,
      next = canonicalRelation(corrected[2])!;
    return old === next ? undefined : { old, new: next };
  }
  const removed = retract.exec(statement);
  if (removed) return { old: canonicalRelation(removed[1])!, new: '' };
  const added = add.exec(statement);
  if (added) return { old: '', new: canonicalRelation(added[1])! };
}
