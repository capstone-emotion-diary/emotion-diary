import type { SentContent } from './sendCheck';
import type { DiaryStatus } from '../diary/types';
import type { ConversationStyle } from './styles';

// 대화 목록과 메시지 화면에 표시하는 상태.
export type LocalMessage = {
  id: string;
  from: 'user' | 'ai';
  text: string;
  // 내 메시지: 개인정보를 가려서 서버로 보냈으면 true("가려서 보냄")
  masked?: boolean;
  sentContent?: SentContent;
  // AI 답: 참고한 지난 대화 수(서버 memory.sources 개수, 최대 3)
  memorySources?: number;
  // 내 메시지: 02-1 보내기 전 확인 시트가 열려 있는 동안 true
  checking?: boolean;
  // 09 오류 코드(마스킹 모듈·대화 서버). 문구는 conversation/errors.ts에서 정한다.
  error?: string;
};

export type LocalConversation = {
  id: string;
  startedAt: Date;
  // 마지막으로 말한 시각. 아직 보낸 말이 없으면 없다.
  lastAt?: Date;
  undated?: boolean;
  historyState?: 'unloaded' | 'loading' | 'failed';
  closing?: boolean;
  recovery?: import('./turnRecovery').TurnRecovery;
  editedDraft?: { text: string; requestId: string };
  closeError?: boolean;
  style: ConversationStyle;
  initialStyle?: ConversationStyle;
  changingStyle?: boolean;
  preview?: boolean;
  // active: 진행 중, closed: 끝난 대화(읽기만 가능)
  status: 'active' | 'closed';
  messages: LocalMessage[];
  // 보낸 뒤 처리 단계: 개인정보 가리는 중 → 답변 기다리는 중
  processing?: 'masking' | 'waiting';
  replyPreview?: string;
  // 보내지 못한 메시지 수(서버 pending_request_ids)
  pendingCount?: number;
  sendError?: string;
  // 이 대화로 만든 일기. none은 일기로 정리하지 않은 끝난 대화.
  diary?: { status: DiaryStatus | 'none'; title?: string };
};

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];

// Figma 표기: "11월 12일 (수)"
export function formatDay(date: Date): string {
  return `${date.getMonth() + 1}월 ${date.getDate()}일 (${WEEKDAYS[date.getDay()]})`;
}

// Figma 표기: "오후 9:41"
export function formatTime(date: Date): string {
  const h = date.getHours();
  const m = String(date.getMinutes()).padStart(2, '0');
  return `${h < 12 ? '오전' : '오후'} ${h % 12 === 0 ? 12 : h % 12}:${m}`;
}

let sequence = 0;

export function localId(prefix: string): string {
  sequence += 1;
  return `${prefix}-${Date.now().toString(36)}-${sequence}`;
}
