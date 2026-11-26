import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from 'react';

import type { SentContent } from './sendCheck';
import { localId, type LocalConversation } from './local';
import { DEFAULT_STYLE, type ConversationStyle } from './styles';

type ConversationsValue = {
  conversations: LocalConversation[];
  // 시트를 다시 열면 지난번에 고른 방식이 먼저 선택돼 있다(앱을 껐다 켜면 처음 값).
  lastStyle: ConversationStyle;
  start: (style: ConversationStyle) => string;
  send: (id: string, content: SentContent) => void;
};

const ConversationsContext = createContext<ConversationsValue | null>(null);

// 대화는 서버 연결 전이라 이번 실행 동안만 메모리에 둔다.
export function ConversationsProvider({ children }: { children: ReactNode }) {
  const [conversations, setConversations] = useState<LocalConversation[]>([]);
  const [lastStyle, setLastStyle] = useState<ConversationStyle>(DEFAULT_STYLE);

  const start = useCallback((style: ConversationStyle) => {
    const conversation: LocalConversation = {
      id: localId('conversation'),
      startedAt: new Date(),
      style,
      status: 'active',
      messages: [],
    };
    setLastStyle(style);
    setConversations((list) => [conversation, ...list]);
    return conversation.id;
  }, []);

  const send = useCallback((id: string, sentContent: SentContent) => {
    const text = sentContent.parts
      .map((p) => (p.kind === 'mask' ? p.sent : p.text))
      .join('');
    const message = {
      id: localId('message'),
      from: 'user' as const,
      text,
      sentContent,
    };
    setConversations((list) =>
      list.map((c) =>
        c.id === id
          ? {
              ...c,
              lastAt: new Date(),
              messages: [...c.messages, message],
            }
          : c,
      ),
    );
  }, []);

  const value = useMemo(
    () => ({ conversations, lastStyle, start, send }),
    [conversations, lastStyle, start, send],
  );
  return (
    <ConversationsContext.Provider value={value}>
      {children}
    </ConversationsContext.Provider>
  );
}

export function useConversations(): ConversationsValue {
  const value = useContext(ConversationsContext);
  if (!value) throw new Error('ConversationsProvider_missing');
  return value;
}
