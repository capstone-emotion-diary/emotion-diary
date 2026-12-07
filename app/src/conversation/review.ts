import type { MaskedPart, MaskPick } from './sendCheck';

export type WordSelection = {
  partIndex: number;
  start: number;
  end: number;
};

export function maskSelection(
  parts: MaskedPart[],
  selection: WordSelection,
  choice: MaskPick,
  id: string,
): MaskedPart[] {
  const { partIndex, start, end } = selection;
  const part = parts[partIndex];
  if (!part || (part.kind === 'mask' && part.type === 'SENSITIVE'))
    return parts;
  const source = part.kind === 'mask' ? part.original : part.text;
  if (start < 0 || end > source.length || start >= end) return parts;
  const original = source.slice(start, end);
  const label = {
    PERSON: '사람',
    ORG: '기관',
    PHONE: '전화',
    EMAIL: '이메일',
    ADDRESS: '주소',
  }[choice.type];
  const mask: MaskedPart = {
    kind: 'mask',
    id,
    original,
    type: choice.type,
    label,
    sent: label,
  };
  const replacement: MaskedPart[] = [];
  if (start) replacement.push({ kind: 'text', text: source.slice(0, start) });
  replacement.push(mask);
  if (end < source.length)
    replacement.push({ kind: 'text', text: source.slice(end) });
  return [
    ...parts.slice(0, partIndex),
    ...replacement,
    ...parts.slice(partIndex + 1),
  ];
}
