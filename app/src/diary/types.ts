import type { DiaryMood } from './mood';
import type { MaskType } from '../theme/tokens';

// draft: 검토 중 초안, confirmed: 확정됨,
// stale: 확정 뒤 대화가 바뀌어 다시 확정해야 함(서버 stale_diary_revision)
export type DiaryStatus = 'draft' | 'confirmed' | 'stale';

// 이 폰에서 원래 말로 되살린 부분. 05 화면 본문에 밑줄로 보인다.
export type RestoredSpan = {
  // body 안의 위치(UTF-16 인덱스, end는 포함하지 않음)
  start: number;
  end: number;
  type: MaskType;
  // 서버에 대신 간 표현. 예: "건강 문제", "주소 A"
  sentAs: string;
};

// 04 일기 목록·04-1 달력·05 일기 초안·확정이 그리는 일기 한 편.
// 서버 diary-draft 응답(masked_text)을 폰에서 되살린 뒤 화면용으로 옮긴 모양이다.
export type DiaryEntry = {
  id: string;
  // 일기의 날짜(그날 대화 기준)
  date: Date;
  // 서버 응답에는 아직 제목이 없다. 없으면 날짜로 대신한다.
  title?: string;
  body: string;
  status: DiaryStatus;
  masked?: { title?: string; body: string };
  // 초안을 만든 내 발언 수(source_request_ids 개수)
  sourceCount: number;
  sourceReview?: {
    draftId: string;
    draftRevision: number;
    sourceRevision: number;
    requestIds: string[];
  };
  restored: RestoredSpan[];
  mood?: DiaryMood | null;
  partialNativeRestore?: boolean;
  recoveredNames?: boolean;
};

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];

export function formatDiaryDay(date: Date): string {
  return `${date.getMonth() + 1}월 ${date.getDate()}일 (${WEEKDAYS[date.getDay()]})`;
}

export function diaryTitle(entry: DiaryEntry): string {
  return (
    entry.title ??
    `${entry.date.getMonth() + 1}월 ${entry.date.getDate()}일의 일기`
  );
}

export function sameDay(a: Date, b: Date): boolean {
  return (
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate()
  );
}

// 받침이 있고 ㄹ 받침이 아니면 "으로", 아니면 "로". 한글이 아니면 "로".
function roParticle(word: string): string {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  if (code < 0 || code >= 11172) return '로';
  const final = code % 28;
  return final !== 0 && final !== 8 ? '으로' : '로';
}

// 05 안내 박스 문구.
export function restoredNotice(restored: RestoredSpan[]): string {
  const memory = '확정한 일기는 다음 대화에서 기억으로 쓰여요.';
  const sent = Array.from(new Set(restored.map((r) => r.sentAs)));
  if (sent.length === 0) return memory;
  const quoted = sent.map((s) => `"${s}"`).join(', ');
  const particle = roParticle(sent[sent.length - 1]);
  return `밑줄 친 말은 서버에 ${quoted}${particle} 갔고 이 폰에서만 원래 말로 되살렸어요. ${memory}`;
}

// 본문을 밑줄 부분과 나머지로 나눈다. 겹치거나 범위를 벗어난 span은 버린다.
export function splitRestored(
  body: string,
  restored: RestoredSpan[],
): { text: string; span?: RestoredSpan }[] {
  const parts: { text: string; span?: RestoredSpan }[] = [];
  let at = 0;
  for (const span of [...restored].sort((a, b) => a.start - b.start)) {
    if (span.start < at || span.end > body.length || span.end <= span.start)
      continue;
    if (span.start > at) parts.push({ text: body.slice(at, span.start) });
    parts.push({ text: body.slice(span.start, span.end), span });
    at = span.end;
  }
  if (at < body.length) parts.push({ text: body.slice(at) });
  return parts;
}
