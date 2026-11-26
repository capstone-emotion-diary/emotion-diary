import type { ConversationStyle } from './styles';

// 화면용 대화 상태. 서버(BackgroundConversation) 연결 전이라 앱 메모리에만 있다.
export type LocalMessage = {
  id: string;
  from: 'user' | 'ai';
  text: string;
};

export type LocalConversation = {
  id: string;
  startedAt: Date;
  style: ConversationStyle;
  messages: LocalMessage[];
};

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];

// Figma 표기: "11월 12일 (수)"
export function formatDay(date: Date): string {
  return `${date.getMonth() + 1}월 ${date.getDate()}일 (${WEEKDAYS[date.getDay()]})`;
}

let sequence = 0;

export function localId(prefix: string): string {
  sequence += 1;
  return `${prefix}-${Date.now().toString(36)}-${sequence}`;
}
