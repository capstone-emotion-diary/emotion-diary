import {
  categoryKeys,
  sensitiveReplacement,
  type SensitiveSettings,
} from '../settings/sensitivePolicy.ts';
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
  settings?: SensitiveSettings,
): MaskedPart[] {
  const { partIndex, start, end } = selection;
  const part = parts[partIndex];
  if (!part || (part.kind === 'mask' && part.sensitiveMode)) return parts;
  const source = part.kind === 'mask' ? part.original : part.text;
  if (start < 0 || end > source.length || start >= end) return parts;
  const original = source.slice(start, end);
  const label =
    choice.type === 'SENSITIVE'
      ? {
          건강: '건강 문제',
          '종교·신념': '종교 관련',
          '정치 성향': '정치 성향',
          '그 밖의 민감정보': '민감정보',
        }[choice.category]
      : {
          PERSON: '사람',
          ORG: '기관',
          PHONE: '전화',
          EMAIL: '이메일',
          ADDRESS: '주소',
        }[choice.type];
  const mode =
    choice.type === 'SENSITIVE'
      ? settings?.[categoryKeys[choice.category]]
      : undefined;
  const sent = mode ? sensitiveReplacement(original, mode, label) : label;
  const mask: MaskedPart = {
    kind: 'mask',
    id,
    original,
    type: choice.type,
    label: sent,
    sent,
    ...(mode ? { sensitiveMode: mode } : {}),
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
