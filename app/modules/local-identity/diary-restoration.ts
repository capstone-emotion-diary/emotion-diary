const tokenPattern = /\[(PERSON|ORG|PHONE|EMAIL)_[0-9]{3,}\]/g;
// Only standalone particles and a small set of following auxiliary particles.
// Do not mistake the start of a word (과학, 이름, 가방, 로봇) for a particle.
const particlePattern =
  /^(으로|로|은|는|이|가|을|를|과|와)(?=(?:도|만|는|은|요|까지|부터|조차|마저|라도|든지)*(?:$|[^\p{L}\p{N}_]))/u;

function correctedParticle(name: string, particle: string): string {
  const normalized = name.normalize('NFC').trimEnd();
  const last = normalized.codePointAt(normalized.length - 1);
  // Do not guess the pronunciation of Latin text, digits or punctuation.
  if (last === undefined || last < 0xac00 || last > 0xd7a3) return particle;
  const jong = (last - 0xac00) % 28;
  if (particle === '으로' || particle === '로')
    return jong === 0 || jong === 8 ? '로' : '으로';
  for (const [closed, open] of [
    ['은', '는'],
    ['이', '가'],
    ['을', '를'],
    ['과', '와'],
  ])
    if (particle === closed || particle === open) return jong ? closed : open;
  return particle;
}

/** Render locally; the caller must validate token authorization in resolve(). */
export function restoreDiaryTokens(
  text: string,
  resolve: (token: string, prefix: string) => string | undefined,
  onRestored?: (token: string, start: number, end: number) => void,
): string {
  let cursor = 0;
  let result = '';
  for (const match of text.matchAll(tokenPattern)) {
    const start = match.index;
    const end = start + match[0].length;
    const name = resolve(match[0], match[1]);
    result += text.slice(cursor, start);
    cursor = end;
    if (name === undefined) {
      result += match[0];
      continue;
    }
    onRestored?.(match[0], result.length, result.length + name.length);
    result += name;
    if (match[1] !== 'PERSON' && match[1] !== 'ORG') continue;
    const particle = text.slice(end).match(particlePattern)?.[1];
    if (particle) {
      result += correctedParticle(name, particle);
      cursor += particle.length;
    }
  }
  return result + text.slice(cursor);
}
