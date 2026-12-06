import type { MaskType } from '../theme/tokens';
import type { Confirmation } from '../../modules/local-identity/pipeline-types';

// 02-1 보내기 전 확인·03 보낸 내용 보기가 그리는 "가린 문장".
// 기기에서 검토하고 확정한 가림 결과를 화면용으로 옮긴 모양이다.
// 원문(original)은 이 폰 화면에만 쓰고 로그·서버로 보내지 않는다.
export type MaskedPart =
  | { kind: 'text'; text: string }
  | {
      kind: 'mask';
      id: string;
      // 화면에 보이는 가림 표시. 예: "사람 A", "건강 문제"
      label: string;
      type: MaskType;
      // 서버에 보낸 값. 예: "[PERSON_001]", 민감정보는 바꾼 표현 그대로
      sent: string;
      original: string;
      sensitiveMode?: 'mask' | 'meaning' | 'notify';
    }
  // 모델이 놓친 것 같은 후보(아직 가리지 않음)
  | { kind: 'suggestion'; id: string; text: string };

// "가릴 항목"·"가려진 항목" 목록의 한 줄.
export type MaskItem = {
  id: string;
  label: string;
  type: MaskType;
  // 원문과 덧붙임. 예: "김수정 (수정이 · 걔)", "우울증 · 뜻만 남김"
  detail: string;
  // 03 오른쪽 작은 글. 예: "폰에만", "직접 가림", "뜻만 남김"
  note?: string;
};

export type SentContent = {
  // Local pre-Cleaner parts for verifying the approved payload and restoring an editable draft.
  sourceParts?: Exclude<MaskedPart, { kind: 'suggestion' }>[];
  policyKey?: string;
  parts: Exclude<MaskedPart, { kind: 'suggestion' }>[];
  items: MaskItem[];
};

export type PreparedSend = {
  requestId: string;
  confirmations: Confirmation[];
  sentContent: SentContent;
};

// 02 인물 확인: 같은 이름 후보.
export type WhoCandidate = {
  entityId: string;
  name: string;
  aliases: string[];
  confirmed: boolean;
  lastSeen?: Date;
};

export type WhoCheck = {
  partId: string;
  requiresAliasReview?: true;
  // 문장에 나온 부름말. 예: "수정이"
  surface: string;
  // 그 부름말이 나온 문장(이 폰 화면에만)
  quote: string;
  candidates: WhoCandidate[];
};

// 고른 결과. not_name("이름 아님")은 아직 마스킹 모듈 Confirmation에 없다.
export type WhoChoice =
  | { kind: 'existing'; entityId: string }
  | { kind: 'new' }
  | { kind: 'not_name' };

export function sameChoice(a: WhoChoice | undefined, b: WhoChoice): boolean {
  if (!a || a.kind !== b.kind) return false;
  return a.kind !== 'existing' || a.entityId === (b as typeof a).entityId;
}

// 02-2에서 고르는 가림 종류. 민감정보는 범주를 함께 고른다.
export const SENSITIVE_CATEGORIES = [
  '건강',
  '종교·신념',
  '정치 성향',
  '그 밖의 민감정보',
] as const;
export type SensitiveCategory = (typeof SENSITIVE_CATEGORIES)[number];
export type MaskPick =
  | { type: Exclude<MaskType, 'SENSITIVE'> }
  | { type: 'SENSITIVE'; category: SensitiveCategory };

// 따옴표로 감싼 말 뒤 조사: quoted('수정이', '은', '는') → "‘수정이’는"
export function quoted(word: string, afterFinal: string, afterVowel: string) {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  const final = code >= 0 && code < 11172 && code % 28 !== 0;
  return `‘${word}’${final ? afterFinal : afterVowel}`;
}
