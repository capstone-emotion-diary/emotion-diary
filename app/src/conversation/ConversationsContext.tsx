import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';

import type { PreparedSend, SentContent } from './sendCheck';
import { localId, type LocalConversation, type LocalMessage } from './local';
import { failureText, type TurnRecovery } from './turnRecovery';
import { Platform } from 'react-native';
import {
  loadDeviceHistory,
  reconcileFailedTurn,
  sessionCard,
} from './deviceHistory';
import { useAuth } from '../auth/AuthContext';
import { DEFAULT_STYLE, type ConversationStyle } from './styles';

type ConversationsValue = {
  conversations: LocalConversation[];
  historyError: boolean;
  refreshList: () => Promise<void>;
  openHistory: (id: string) => Promise<void>;
  close: (id: string) => Promise<void>;
  // 시트를 다시 열면 지난번에 고른 방식이 먼저 선택돼 있다(앱을 껐다 켜면 처음 값).
  lastStyle: ConversationStyle;
  start: (style: ConversationStyle) => Promise<string>;
  changeStyle: (id: string, style: ConversationStyle) => Promise<void>;
  send: (id: string, turn: PreparedSend) => Promise<void>;
  retry: (
    id: string,
    consent?: Extract<TurnRecovery, { kind: 'regenerate' }>,
  ) => Promise<void>;
  discard: (id: string, requestId: string, edit: boolean) => Promise<void>;
  finishDiary: (id: string) => void;
  startPreview: (style: ConversationStyle) => string;
  sendPreview: (id: string, content: SentContent) => void;
};

const ConversationsContext = createContext<ConversationsValue | null>(null);

export function ConversationsProvider({ children }: { children: ReactNode }) {
  const { openConversation, session } = useAuth();
  const [historyError, setHistoryError] = useState(false);
  const [conversations, setConversations] = useState<LocalConversation[]>([]);
  const [lastStyle, setLastStyle] = useState<ConversationStyle>(DEFAULT_STYLE);
  const recovering = useRef(new Set<string>());
  const closing = useRef(new Set<string>());
  const pending = useRef(new Map<string, PreparedSend>());
  const sending = useRef(new Set<string>());
  const changing = useRef(new Set<string>());

  const add = useCallback(
    (id: string, style: ConversationStyle, preview = false) => {
      const conversation: LocalConversation = {
        id,
        style,
        initialStyle: style,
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

  const refreshList = useCallback(async () => {
    if (!session || Platform.OS !== 'android') return;
    await openConversation()
      .then((client) => client.deviceSessions())
      .then((rows) => {
        const cards = rows.map(sessionCard).reverse();
        setHistoryError(false);
        setConversations((list) => [
          ...list,
          ...cards.filter((row) => !list.some((c) => c.id === row.id)),
        ]);
      })
      .catch(() => setHistoryError(true));
  }, [openConversation, session]);
  useEffect(() => {
    void refreshList();
  }, [refreshList]);
  const applyHistory = useCallback(
    (
      id: string,
      result: Awaited<ReturnType<typeof loadDeviceHistory>>,
      failedSend?: string,
    ) => {
      update(id, (c) => ({
        ...c,
        messages: result.messages,
        style: result.style,
        status: result.status,
        startedAt: result.startedAt ?? c.startedAt,
        undated: !result.startedAt && c.undated,
        lastAt: result.lastAt ?? c.lastAt,
        historyState: undefined,
        closeError: result.status === 'closed' ? false : c.closeError,
        pendingCount: result.pending ? 1 : 0,
        recovery: result.recovery,
        ...(failedSend !== undefined
          ? { processing: undefined, replyPreview: undefined }
          : {}),
        sendError: result.pending
          ? failureText(result.pending.rejection ?? failedSend, result.recovery)
          : undefined,
      }));
      if (!result.pending) pending.current.delete(id);
    },
    [update],
  );
  const openHistory = useCallback(
    async (id: string) => {
      if (
        recovering.current.has(id) ||
        sending.current.has(id) ||
        changing.current.has(id)
      )
        return;
      recovering.current.add(id);
      update(id, (c) => ({ ...c, historyState: 'loading' }));
      try {
        const client = await openConversation();
        applyHistory(id, await loadDeviceHistory(client, id));
      } catch (cause) {
        const code = cause instanceof Error ? cause.message : '';
        const terminal =
          code === 'conversation_memory_changed_start_new_session' ||
          code === 'conversation_not_found';
        update(id, (c) => ({
          ...c,
          messages: terminal ? [] : c.messages,
          historyState: 'failed',
          ...(terminal
            ? {
                recovery: { kind: 'new', requestId: id },
                sendError: failureText(code, { kind: 'new', requestId: id }),
              }
            : {}),
        }));
      } finally {
        recovering.current.delete(id);
      }
    },
    [applyHistory, openConversation, update],
  );
  const close = useCallback(
    async (id: string) => {
      if (
        closing.current.has(id) ||
        sending.current.has(id) ||
        changing.current.has(id)
      )
        return;
      closing.current.add(id);
      update(id, (c) => ({ ...c, closing: true, closeError: false }));
      try {
        const client = await openConversation();
        await client.resumeClose(id);
        update(id, (c) => ({
          ...c,
          status: 'closed',
          closing: false,
          closeError: false,
        }));
      } catch {
        update(id, (c) => ({ ...c, closing: false, closeError: true }));
      } finally {
        closing.current.delete(id);
      }
    },
    [openConversation, update],
  );
  const start = useCallback(
    async (style: ConversationStyle) => {
      const client = await openConversation();
      const id = await client.startSession(style);
      return add(id, style);
    },
    [add, openConversation],
  );

  const startPreview = useCallback(
    (style: ConversationStyle) => add(localId('preview'), style, true),
    [add],
  );
  const changeStyle = useCallback(
    async (id: string, style: ConversationStyle) => {
      const current = conversations.find((c) => c.id === id);
      if (!current) throw new Error('unknown_local_conversation');
      if (current.status === 'closed') throw new Error('conversation_closed');
      if (
        changing.current.has(id) ||
        sending.current.has(id) ||
        closing.current.has(id) ||
        recovering.current.has(id) ||
        pending.current.has(id) ||
        current.pendingCount ||
        current.closeError
      )
        throw new Error('conversation_busy');

      changing.current.add(id);
      update(id, (c) => ({ ...c, changingStyle: true }));
      try {
        if (!current.preview) {
          const client = await openConversation();
          try {
            await client.changeStyle(id, style);
          } catch (cause) {
            // An interrupted reply or a change on another device needs reconciliation.
            const history = await loadDeviceHistory(client, id).catch(
              () => undefined,
            );
            if (!history) {
              update(id, (c) => ({ ...c, historyState: 'failed' }));
              throw cause;
            }
            applyHistory(id, history);
            if (history.style !== style || history.status !== 'active')
              throw cause;
          }
        }
        update(id, (c) => ({
          ...c,
          initialStyle: c.initialStyle ?? c.style,
          style,
        }));
        setLastStyle(style);
      } finally {
        changing.current.delete(id);
        update(id, (c) => ({ ...c, changingStyle: false }));
      }
    },
    [conversations, openConversation, applyHistory, update],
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

  const noteFailure = useCallback(
    async (id: string, requestId: string, cause: unknown) => {
      const code = cause instanceof Error ? cause.message : '';
      let recovery: TurnRecovery | undefined;
      try {
        const client = await openConversation();
        const result = await reconcileFailedTurn(client, id, requestId, code);
        if (result.kind === 'history') {
          applyHistory(id, result.history, code);
          return;
        }
        if (result.kind === 'rejected') recovery = result.recovery;
        else if (pending.current.has(id)) {
          // No wire request can have been made before the outbox transaction.
          recovery = { kind: 'edit', requestId };
        }
      } catch {
        /* Keep the same pending request if status cannot be established. */
      }
      update(id, (c) => ({
        ...c,
        processing: undefined,
        pendingCount: 1,
        recovery,
        sendError: failureText(code, recovery),
      }));
    },
    [applyHistory, openConversation, update],
  );
  const discard = useCallback(
    async (id: string, requestId: string, edit: boolean) => {
      if (sending.current.has(id)) return;
      sending.current.add(id);
      try {
        const client = await openConversation();
        const saved = (await client.deviceOutbox(id)).find(
          (row) => row.requestId === requestId,
        );
        const local = pending.current.get(id);
        if (!saved && local?.requestId !== requestId) return;
        const original = saved
          ? await client.discardRejected(id, requestId)
          : (local!.sentContent.sourceParts ?? local!.sentContent.parts)
              .map((p) => (p.kind === 'text' ? p.text : p.original))
              .join('');
        pending.current.delete(id);
        update(id, (c) => ({
          ...c,
          messages: c.messages.filter((m) => m.id !== requestId),
          pendingCount: 0,
          sendError: undefined,
          recovery: undefined,
          editedDraft: edit ? { requestId, text: original } : undefined,
        }));
      } catch {
        update(id, (c) => ({
          ...c,
          sendError: '대기 상태를 다시 확인한 후 시도해 주세요.',
        }));
      } finally {
        sending.current.delete(id);
      }
    },
    [openConversation, update],
  );
  const send = useCallback(
    async (id: string, turn: PreparedSend) => {
      if (changing.current.has(id)) throw new Error('local_style_pending');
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
        replyPreview: undefined,
        sendError: undefined,
        recovery: undefined,
        editedDraft: undefined,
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
          true,
          turn.sentContent,
          (replyPreview) => update(id, (c) => ({ ...c, replyPreview })),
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
          replyPreview: undefined,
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
        update(id, (c) => ({ ...c, replyPreview: undefined }));
        await noteFailure(id, turn.requestId, cause);
      } finally {
        sending.current.delete(id);
      }
    },
    [update, openConversation, noteFailure],
  );

  const retry = useCallback(
    async (
      id: string,
      consent?: Extract<TurnRecovery, { kind: 'regenerate' }>,
    ) => {
      const turn = pending.current.get(id);
      if (turn && !consent) {
        await send(id, turn);
        return;
      }
      if (sending.current.has(id)) return;
      sending.current.add(id);
      update(id, (c) => ({
        ...c,
        processing: 'waiting',
        replyPreview: undefined,
      }));
      let rid = consent?.requestId ?? '';
      try {
        const client = await openConversation();
        const saved = (await client.deviceOutbox(id)).find(
          (row) => !row.response,
        );
        if (saved && (!consent || consent.requestId === saved.requestId)) {
          rid = saved.requestId;
          await client.send(
            id,
            saved.requestId,
            saved.useMemory,
            consent?.attempt,
            undefined,
            (replyPreview) => update(id, (c) => ({ ...c, replyPreview })),
          );
        }
      } catch (cause) {
        update(id, (c) => ({ ...c, replyPreview: undefined }));
        await noteFailure(id, rid, cause);
        return;
      } finally {
        sending.current.delete(id);
        update(id, (c) => ({
          ...c,
          processing: undefined,
          replyPreview: undefined,
        }));
      }
      await openHistory(id);
    },
    [send, openConversation, openHistory, update, noteFailure],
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
      historyError,
      refreshList,
      openHistory,
      close,
      lastStyle,
      start,
      changeStyle,
      send,
      retry,
      finishDiary,
      discard,
      startPreview,
      sendPreview,
    }),
    [
      conversations,
      historyError,
      refreshList,
      openHistory,
      close,
      lastStyle,
      start,
      changeStyle,
      send,
      retry,
      finishDiary,
      discard,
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
