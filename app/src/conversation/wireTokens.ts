import type { MaskedPart, SentContent } from './sendCheck';

// 서버 계약(ai/privmask/protocol.py의 TOKEN)과 같은 네 종류만 토큰으로 바꾼다.
// 주소·민감정보는 서버 토큰이 없어서 지금처럼 바꾼 표현(label)을 그대로 보낸다.
const WIRE_TYPES = ['PERSON', 'ORG', 'PHONE', 'EMAIL'] as const;
type WireType = (typeof WIRE_TYPES)[number];

const TOKEN = /^\[(PERSON|ORG|PHONE|EMAIL)_([0-9]{3,})\]$/;

function isWireType(type: string): type is WireType {
  return (WIRE_TYPES as readonly string[]).includes(type);
}

function key(type: WireType, original: string) {
  return `${type}\u0000${original.trim()}`;
}

// 이번 메시지의 가린 부분에 [PERSON_001] 같은 전송 토큰을 붙인다.
// 같은 대화에서 앞서 보낸 메시지(previous)와 같은 종류·같은 원문이면 같은 토큰을 다시 쓰고,
// 처음 나온 원문은 종류별로 다음 번호를 받는다. 원문은 이 폰 안의 비교에만 쓴다.
export function assignWireTokens(
  content: SentContent,
  previous: SentContent[],
): SentContent {
  const tokens = new Map<string, string>();
  const used: Record<WireType, number> = {
    PERSON: 0,
    ORG: 0,
    PHONE: 0,
    EMAIL: 0,
  };
  for (const earlier of previous)
    for (const part of earlier.parts) {
      if (part.kind !== 'mask' || !isWireType(part.type)) continue;
      const match = TOKEN.exec(part.sent);
      if (!match || match[1] !== part.type) continue;
      tokens.set(key(part.type, part.original), part.sent);
      used[part.type] = Math.max(used[part.type], Number(match[2]));
    }

  const parts = content.parts.map((part) => {
    if (part.kind !== 'mask' || !isWireType(part.type)) return part;
    const k = key(part.type, part.original);
    let token = tokens.get(k);
    if (!token) {
      used[part.type] += 1;
      token = `[${part.type}_${String(used[part.type]).padStart(3, '0')}]`;
      tokens.set(k, token);
    }
    return { ...part, sent: token };
  });
  return { parts, items: content.items };
}

// 서버로 나갈 문장 한 줄. 가림 표시가 아니라 전송 값(토큰)을 그대로 이어 붙인다.
export function wireText(parts: MaskedPart[]): string {
  return parts.map((p) => (p.kind === 'mask' ? p.sent : p.text)).join('');
}
