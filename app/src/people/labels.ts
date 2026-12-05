import type { MaskType } from '../theme/tokens';

// 07 인물 목록이 그리는 대응표 한 줄. 폰 안의 대응표(Entity)에서 화면에 필요한 것만 옮긴다.
// 원문 이름(name)·별칭은 화면에만 쓰고 로그나 서버로 보내지 않는다.
export type PeopleEntityType =
  'PERSON' | 'ORGANIZATION' | 'PHONE' | 'EMAIL' | 'ADDRESS';

export type PeopleEntity = {
  id: string;
  type: PeopleEntityType;
  name: string;
  // 서버로 가는 토큰. 예: [PERSON_001]. 화면에는 maskLabel()로 바꿔 보여준다.
  token: string;
  // provisional: 모델이 자동으로 판단한 것, confirmed: 사용자가 확인한 것
  status: 'provisional' | 'confirmed';
  deferred?: boolean;
  // 대표 이름을 뺀 다른 부름말
  aliases: string[];
};

const maskNames: Record<PeopleEntityType, string> = {
  PERSON: '사람',
  ORGANIZATION: '기관',
  PHONE: '전화',
  EMAIL: '이메일',
  ADDRESS: '주소',
};

const maskTypes: Record<PeopleEntityType, MaskType> = {
  PERSON: 'PERSON',
  ORGANIZATION: 'ORG',
  PHONE: 'PHONE',
  EMAIL: 'EMAIL',
  ADDRESS: 'ADDRESS',
};

export function maskType(type: PeopleEntityType): MaskType {
  return maskTypes[type];
}

// 1 → A, 26 → Z, 27 → AA (엑셀 열 이름과 같은 방식)
function letters(n: number): string {
  let out = '';
  for (let k = n; k > 0; k = Math.floor((k - 1) / 26)) {
    out = String.fromCharCode(65 + ((k - 1) % 26)) + out;
  }
  return out;
}

// [PERSON_001] → "사람 A". 토큰 번호가 같으면 늘 같은 글자가 나온다.
export function maskLabel(type: PeopleEntityType, token: string): string {
  const match = /_(\d+)\]$/.exec(token);
  const n = match ? Number(match[1]) : 0;
  return n > 0 ? `${maskNames[type]} ${letters(n)}` : maskNames[type];
}

// 마지막 글자에 받침이 있으면 true. 한글이 아니면 받침 없는 것으로 본다.
function hasFinal(word: string): boolean {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  return code >= 0 && code < 11172 && code % 28 !== 0;
}

// 자동 판단 카드 문구: ‘서연’과 ‘이서연’을 같은 사람으로 이었어요. 맞나요?
export function linkQuestion(entity: PeopleEntity): string {
  const quoted = (w: string) => `‘${w}’`;
  const what = entity.type === 'PERSON' ? '사람' : '대상';
  // 따옴표 뒤 조사는 따옴표 안 마지막 글자의 받침을 따른다.
  const name = quoted(entity.name) + (hasFinal(entity.name) ? '을' : '를');
  if (entity.deferred)
    return `${name} 누구와 연결할지 보류했어요. 별도 인물로 확인할까요?`;
  if (entity.aliases.length === 0) {
    return `${name} 새 ${what}으로 저장했어요. 맞나요?`;
  }
  const alias = entity.aliases.map(quoted).join(', ');
  const last = entity.aliases[entity.aliases.length - 1];
  return `${alias}${hasFinal(last) ? '과' : '와'} ${name} 같은 ${what}으로 이었어요. 맞나요?`;
}
