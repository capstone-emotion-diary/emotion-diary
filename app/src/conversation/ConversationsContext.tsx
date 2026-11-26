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
  deviceConversations: Record<string, DeviceConversation>;
  updateDeviceConversation: (
    id: string,
    update: Partial<DeviceConversation>,
  ) => void;
  recordDeviceTurn: (id: string, turn: DeviceTurn) => void;
  finishDeviceDiary: (sessionId: string) => void;
};

type DeviceConversation = {
  sessionId?: string;
  pending?: { requestId: string; text: string };
};

type DeviceTurn = {
  requestId: string;
  text: string;
  reply: string;
  sentContent: SentContent;
  masked: boolean;
  memorySources: number;
  memorySourceIds: string[];
};

const ConversationsContext = createContext<ConversationsValue | null>(null);

export function ConversationsProvider({ children }: { children: ReactNode }) {
  const [conversations, setConversations] = useState<LocalConversation[]>([]);
  const [deviceConversations, setDeviceConversations] = useState<
    Record<string, DeviceConversation>
  >({});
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

  const updateDeviceConversation = useCallback(
    (id: string, update: Partial<DeviceConversation>) => {
      setDeviceConversations((existing) => ({
        ...existing,
        [id]: { ...existing[id], ...update },
      }));
    },
    [],
  );

  const recordDeviceTurn = useCallback((id: string, turn: DeviceTurn) => {
    setConversations((list) =>
      list.map((conversation) =>
        conversation.id === id &&
        !conversation.messages.some((message) => message.id === turn.requestId)
          ? {
              ...conversation,
              lastAt: new Date(),
              messages: [
                ...conversation.messages,
                {
                  id: turn.requestId,
                  from: 'user',
                  text: turn.text,
                  masked: turn.masked,
                  sentContent: turn.sentContent,
                },
                {
                  id: turn.requestId + '-reply',
                  from: 'ai',
                  text: turn.reply,
                  memorySources: turn.memorySources,
                  memorySourceIds: turn.memorySourceIds,
                },
              ],
            }
          : conversation,
      ),
    );
  }, []);

  const finishDeviceDiary = useCallback(
    (sessionId: string) => {
      const localConversation = Object.entries(deviceConversations).find(
        ([, device]) => device.sessionId === sessionId,
      );
      if (!localConversation) return;
      const [id] = localConversation;
      setConversations((list) =>
        list.map((conversation) =>
          conversation.id === id
            ? {
                ...conversation,
                status: 'closed',
                diary: { status: 'confirmed' },
              }
            : conversation,
        ),
      );
    },
    [deviceConversations],
  );

  const value = useMemo(
    () => ({
      conversations,
      lastStyle,
      start,
      send,
      deviceConversations,
      updateDeviceConversation,
      recordDeviceTurn,
      finishDeviceDiary,
    }),
    [
      conversations,
      lastStyle,
      start,
      send,
      deviceConversations,
      updateDeviceConversation,
      recordDeviceTurn,
      finishDeviceDiary,
    ],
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
