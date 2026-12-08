import type { SentContent } from './sendCheck';

type Part = SentContent['parts'][number];
export type ReceiptPart =
  Part | { kind: 'change'; before: string; after: string };

// Mask tokens are fixed anchors in the two saved versions. Never compare a
// restored name with a server token as though that were a model rewrite.
function textBetweenMasks(parts: Part[]) {
  const runs = [''];
  for (const part of parts) {
    if (part.kind === 'mask') runs.push('');
    else runs[runs.length - 1] += part.text;
  }
  return runs;
}

function compareWords(before: string, after: string): ReceiptPart[] {
  if (before === after) return after ? [{ kind: 'text', text: after }] : [];
  const words = (s: string) => s.match(/\s+|\S+\s*/gu) ?? [];
  const a = words(before);
  const b = words(after);
  // A long rewrite can always be shown verbatim as a single comparison.
  if (!a.length || !b.length || a.length * b.length > 250_000)
    return [{ kind: 'change', before, after }];

  // Align unchanged words, including their whitespace, to retain the exact
  // sent text and show separate edits even within the same sentence.
  const stride = b.length + 1;
  const common = new Uint32Array((a.length + 1) * stride);
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      const k = i * stride + j;
      common[k] =
        a[i] === b[j]
          ? 1 + common[k + stride + 1]
          : Math.max(common[k + stride], common[k + 1]);
    }
  }
  const result: ReceiptPart[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    const startA = i;
    const startB = j;
    if (i < a.length && j < b.length && a[i] === b[j]) {
      while (i < a.length && j < b.length && a[i] === b[j]) {
        i++;
        j++;
      }
      result.push({ kind: 'text', text: b.slice(startB, j).join('') });
    } else {
      while ((i < a.length || j < b.length) && a[i] !== b[j]) {
        const k = i * stride + j;
        if (
          j === b.length ||
          (i < a.length && common[k + stride] >= common[k + 1])
        )
          i++;
        else j++;
      }
      result.push({
        kind: 'change',
        before: a.slice(startA, i).join(''),
        after: b.slice(startB, j).join(''),
      });
    }
  }
  return result;
}

export function receiptParts(
  parts: Part[],
  sourceParts?: Part[],
): ReceiptPart[] {
  if (!sourceParts) return parts;
  const masks = parts.filter((p) => p.kind === 'mask');
  const originals = sourceParts.filter((p) => p.kind === 'mask');
  if (
    masks.length !== originals.length ||
    masks.some(
      (m, i) => m.id !== originals[i].id || m.sent !== originals[i].sent,
    )
  )
    return parts;
  const before = textBetweenMasks(sourceParts);
  const result: ReceiptPart[] = [];
  for (const [i, text] of textBetweenMasks(parts).entries()) {
    result.push(...compareWords(before[i], text));
    if (i < masks.length) result.push(masks[i]);
  }
  return result;
}
