import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from 'react';

import { localId, type LocalConversation } from './local';
import { DEFAULT_STYLE, type ConversationStyle } from './styles';

type ConversationsValue = {
  conversations: LocalConversation[];
  // 시트를 다시 열면 지난번에 고른 방식이 먼저 선택돼 있다(앱을 껐다 켜면 처음 값).
  lastStyle: ConversationStyle;
  start: (style: ConversationStyle) => string;
  recordTurn: (id: string, rid: string, text: string, reply: string) => void;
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

  const recordTurn = useCallback(
    (id: string, rid: string, text: string, reply: string) => {
      setConversations((list) =>
        list.map((c) =>
          c.id === id && !c.messages.some((m) => m.id === rid)
            ? {
                ...c,
                lastAt: new Date(),
                messages: [
                  ...c.messages,
                  { id: rid, from: 'user', text, masked: true },
                  { id: rid + '-reply', from: 'ai', text: reply },
                ],
              }
            : c,
        ),
      );
    },
    [],
  );

  const value = useMemo(
    () => ({ conversations, lastStyle, start, recordTurn }),
    [conversations, lastStyle, start, recordTurn],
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
