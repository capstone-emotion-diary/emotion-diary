import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';

import type { PreparedSend, SentContent } from './sendCheck';
import { localId, type LocalConversation, type LocalMessage } from './local';
import { newRequestId } from './runtime';
import { useAuth } from '../auth/AuthContext';
import { DEFAULT_STYLE, type ConversationStyle } from './styles';

type ConversationsValue = {
  conversations: LocalConversation[];
  // 시트를 다시 열면 지난번에 고른 방식이 먼저 선택돼 있다(앱을 껐다 켜면 처음 값).
  lastStyle: ConversationStyle;
  start: (style: ConversationStyle) => Promise<string>;
  send: (id: string, turn: PreparedSend) => Promise<void>;
  retry: (id: string) => Promise<void>;
  finishDiary: (id: string) => void;
  startPreview: (style: ConversationStyle) => string;
  sendPreview: (id: string, content: SentContent) => void;
};

const ConversationsContext = createContext<ConversationsValue | null>(null);

export function ConversationsProvider({ children }: { children: ReactNode }) {
  const { openConversation } = useAuth();
  const [conversations, setConversations] = useState<LocalConversation[]>([]);
  const [lastStyle, setLastStyle] = useState<ConversationStyle>(DEFAULT_STYLE);
  const creations = useRef(new Map<ConversationStyle, string>());
  const pending = useRef(new Map<string, PreparedSend>());
  const sending = useRef(new Set<string>());

  const add = useCallback(
    (id: string, style: ConversationStyle, preview = false) => {
      const conversation: LocalConversation = {
        id,
        style,
        preview,
        startedAt: new Date(),
        status: 'active',
        messages: [],
      };
      setConversations((list) =>
        list.some((item) => item.id === id) ? list : [conversation, ...list],
      );
      setLastStyle(style);
      return id;
    },
    [],
  );

  const update = useCallback(
    (id: string, change: (c: LocalConversation) => LocalConversation) => {
      setConversations((list) =>
        list.map((c) => (c.id === id ? change(c) : c)),
      );
    },
    [],
  );

  const start = useCallback(
    async (style: ConversationStyle) => {
      const client = await openConversation();
      // The server may have created the session before a response was lost.
      const requestId = creations.current.get(style) ?? newRequestId();
      creations.current.set(style, requestId);
      const id = await client.create(requestId, style);
      creations.current.delete(style);
      return add(id, style);
    },
    [add, openConversation],
  );

  const startPreview = useCallback(
    (style: ConversationStyle) => add(localId('preview'), style, true),
    [add],
  );
  const sendPreview = useCallback(
    (id: string, sentContent: SentContent) => {
      const message: LocalMessage = {
        id: localId('message'),
        from: 'user',
        text: sentContent.parts
          .map((p) => (p.kind === 'mask' ? p.sent : p.text))
          .join(''),
        sentContent,
      };
      update(id, (c) => ({
        ...c,
        lastAt: new Date(),
        messages: [...c.messages, message],
      }));
    },
    [update],
  );

  const send = useCallback(
    async (id: string, turn: PreparedSend) => {
      const previous = pending.current.get(id);
      if (previous && previous.requestId !== turn.requestId)
        throw new Error('local_turn_pending');
      if (sending.current.has(id)) return;
      sending.current.add(id);
      pending.current.set(id, turn);
      const user: LocalMessage = {
        id: turn.requestId,
        from: 'user',
        text: turn.sentContent.parts
          .map((p) => (p.kind === 'mask' ? p.label : p.text))
          .join(''),
      };
      update(id, (c) => ({
        ...c,
        processing: 'waiting',
        sendError: undefined,
        pendingCount: 0,
        lastAt: new Date(),
        messages: c.messages.some((m) => m.id === user.id)
          ? c.messages
          : [...c.messages, user],
      }));
      try {
        const client = await openConversation();
        const reply = await client.finalizeAndSend(
          id,
          turn.requestId,
          turn.confirmations,
        );
        const assistant: LocalMessage = {
          id: `${turn.requestId}-reply`,
          from: 'ai',
          text: reply.restored_text,
        };
        const memory = 'memory' in reply && reply.memory;
        if (
          memory &&
          typeof memory === 'object' &&
          'sources' in memory &&
          Array.isArray(memory.sources)
        )
          assistant.memorySources = memory.sources.length;
        const sent = {
          ...user,
          sentContent: turn.sentContent,
          masked: turn.sentContent.items.length > 0,
        };
        update(id, (c) => ({
          ...c,
          processing: undefined,
          lastAt: new Date(),
          messages: [
            ...c.messages.filter(
              (m) => m.id !== user.id && m.id !== assistant.id,
            ),
            sent,
            assistant,
          ],
        }));
        pending.current.delete(id);
      } catch (cause) {
        const unknown =
          cause instanceof Error && cause.message === 'bedrock_outcome_unknown';
        update(id, (c) => ({
          ...c,
          processing: undefined,
          pendingCount: 1,
          sendError: unknown
            ? '서버가 답변 생성을 마쳤는지 확인할 수 없어요.'
            : '답변을 표시하지 못했어요. 같은 메시지로 다시 시도할 수 있어요.',
        }));
      } finally {
        sending.current.delete(id);
      }
    },
    [update, openConversation],
  );

  const retry = useCallback(
    async (id: string) => {
      const turn = pending.current.get(id);
      if (turn) await send(id, turn);
    },
    [send],
  );

  const finishDiary = useCallback(
    (id: string) => {
      update(id, (c) => ({
        ...c,
        status: 'closed',
        diary: { status: 'confirmed' },
      }));
    },
    [update],
  );

  const value = useMemo(
    () => ({
      conversations,
      lastStyle,
      start,
      send,
      retry,
      finishDiary,
      startPreview,
      sendPreview,
    }),
    [
      conversations,
      lastStyle,
      start,
      send,
      retry,
      finishDiary,
      startPreview,
      sendPreview,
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
