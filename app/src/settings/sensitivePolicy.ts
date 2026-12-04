import type { SentContent } from '../conversation/sendCheck';

export type SensitiveCategory = 'health' | 'religion' | 'politics' | 'other';
export type SensitiveMode = 'mask' | 'meaning' | 'notify';
export type SensitiveSettings = Record<SensitiveCategory, SensitiveMode>;

export const DEFAULT_SENSITIVE: SensitiveSettings = {
  health: 'meaning',
  religion: 'meaning',
  politics: 'meaning',
  other: 'mask',
};

export const STRICT_SENSITIVE: SensitiveSettings = {
  health: 'mask',
  religion: 'mask',
  politics: 'mask',
  other: 'mask',
};

const categories = Object.keys(DEFAULT_SENSITIVE) as SensitiveCategory[];
export const categoryKeys = {
  건강: 'health',
  '종교·신념': 'religion',
  '정치 성향': 'politics',
  '그 밖의 민감정보': 'other',
} as const;

type Rule = { category: SensitiveCategory; pattern: RegExp; meaning: string };
const rules: Rule[] = [
  {
    category: 'health',
    pattern:
      /(?:우울증|공황장애|조울증|당뇨|고혈압)\s*약|항우울제|항불안제|수면제/gu,
    meaning: '약',
  },
  {
    category: 'health',
    pattern: /정신건강의학과|정신과|심리상담센터/gu,
    meaning: '진료 기관',
  },
  {
    category: 'health',
    pattern:
      /우울증|공황장애|조울증|양극성장애|당뇨병|고혈압|항암치료|정신질환/gu,
    meaning: '건강 문제',
  },
  {
    category: 'religion',
    pattern:
      /(?:[가-힣○]{0,12}(?:교회|성당|사찰)|종교)\s*(?:수련회|모임)|주일예배|미사|법회/gu,
    meaning: '종교 모임',
  },
  {
    category: 'religion',
    pattern:
      /기독교|천주교|불교|개신교|이슬람교|무신론|[가-힣○]{0,12}(?:교회|성당|사찰)/gu,
    meaning: '종교 관련 사항',
  },
  {
    category: 'politics',
    pattern:
      /(?:더불어민주당|국민의힘|○{1,4}당|노동조합|노조)\s*(?:집회|당원대회|총회)/gu,
    meaning: '모임 활동',
  },
  {
    category: 'politics',
    pattern: /노동조합|노조|정당\s*가입|정치\s*성향|더불어민주당|국민의힘/gu,
    meaning: '정치·단체 관련 사항',
  },
  {
    category: 'other',
    pattern:
      /성생활|성적\s*지향|범죄\s*경력|전과\s*기록|유전(?:자\s*검사|정보)|성관계/gu,
    meaning: '개인적인 일',
  },
];

export function policyKey(settings: SensitiveSettings) {
  return 'sensitive-v1/' + categories.map((key) => settings[key]).join('/');
}

export function sensitiveReplacement(
  original: string,
  mode: SensitiveMode,
  meaning: string,
) {
  if (mode === 'notify') return original;
  return mode === 'mask' ? '[민감정보]' : meaning;
}

// 먼저 적용한 이름·연락처 표시는 보존한다. 같은 위치에서는 긴 표현을 우선한다.
export function reviewSensitive(
  content: SentContent,
  settings: SensitiveSettings,
) {
  const parts: SentContent['parts'] = [];
  const items = [...content.items];
  let offset = 0;
  let found = false;
  let notify = false;
  const segments: SentContent['parts'] = [];
  for (const part of content.parts) {
    const previous = segments[segments.length - 1];
    if (part.kind === 'text' && previous?.kind === 'text')
      segments[segments.length - 1] = {
        kind: 'text',
        text: previous.text + part.text,
      };
    else segments.push(part);
  }
  for (const part of segments) {
    if (part.kind !== 'text') {
      parts.push(part);
      offset += part.original.length;
      continue;
    }
    const matches = rules
      .flatMap(({ category, pattern, meaning }) =>
        [...part.text.matchAll(pattern)].map((match) => ({
          start: match.index,
          original: match[0],
          category,
          meaning,
        })),
      )
      .sort(
        (a, b) => a.start - b.start || b.original.length - a.original.length,
      );
    let cursor = 0;
    for (const match of matches) {
      if (match.start < cursor) continue;
      if (match.start > cursor)
        parts.push({
          kind: 'text',
          text: part.text.slice(cursor, match.start),
        });
      const mode = settings[match.category];
      const sent = sensitiveReplacement(match.original, mode, match.meaning);
      const id = 'sensitive-' + (offset + match.start);
      parts.push({
        kind: 'mask',
        type: 'SENSITIVE',
        id,
        original: match.original,
        sent,
        label: sent,
        sensitiveMode: mode,
      });
      items.push({
        id,
        type: 'SENSITIVE',
        label: sent,
        detail: match.original,
        note: mode === 'notify' ? '확인 후 원문 전송' : '민감정보 설정',
      });
      found = true;
      notify ||= mode === 'notify';
      cursor = match.start + match.original.length;
    }
    if (cursor < part.text.length)
      parts.push({ kind: 'text', text: part.text.slice(cursor) });
    offset += part.text.length;
  }
  return {
    content: { parts, items, policyKey: policyKey(settings) },
    found,
    notify,
  };
}
