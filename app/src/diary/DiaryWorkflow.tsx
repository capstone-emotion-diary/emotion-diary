import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';

import type { BackgroundConversation } from '../../modules/local-identity/conversation';
import type { DiaryResponse } from '../../modules/local-identity/conversation-types';
import { localId } from '../conversation/local';
import type { DiaryEditDispatch } from './reviewDiaryEdit';
import { useDiaryEditReview } from './useDiaryEditReview';
import type { DiaryEntry } from './types';

type DiaryClient = Pick<
  BackgroundConversation,
  | 'sessions'
  | 'show'
  | 'diarySessions'
  | 'diaryView'
  | 'diaryGenerate'
  | 'prepare'
  | 'finalize'
  | 'diaryEdit'
  | 'generalizeTurn'
  | 'diaryConfirm'
  | 'closeDiarySession'
>;

type DiaryRecord = {
  entry: DiaryEntry;
  response: DiaryResponse;
  pendingClose: boolean;
};

type SaveAttempt = DiaryEditDispatch & {
  draftId: string;
  revision: number;
  body: string;
  edited: boolean;
  editId: string;
  confirmId: string;
};

type DiaryWorkflow = {
  entries: DiaryEntry[];
  pendingCloseIds: ReadonlySet<string>;
  savedDiarySources: ReadonlyMap<string, string>;
  busy: boolean;
  staleDraftId?: string;
  error?: string;
  clearError: () => void;
  refresh: (client: DiaryClient) => Promise<void>;
  generate: (
    client: DiaryClient,
    sessionId: string,
    startedAt?: Date,
  ) => Promise<string>;
  confirm: (diaryId: string, body: string) => Promise<string>;
};

const DiaryContext = createContext<DiaryWorkflow | null>(null);

function errorCode(error: unknown) {
  return error instanceof Error ? error.message : '';
}

function diaryError(error: unknown) {
  switch (errorCode(error)) {
    case 'generalization_sentence_too_long':
      return '민감한 말을 확인하기에 한 문장이 너무 길어요. 줄을 나눠 다시 저장해 주세요.';
    case 'diary_source_limit':
    case 'no_diary_material':
      return '일기에 담을 이야기가 필요해요. 대화를 조금 더 이어가 주세요.';
    case 'diary_turn_pending':
      return '대화 응답을 받은 뒤 일기를 만들어 주세요.';
    case 'privacy_settings_changed':
    case 'privacy_settings_loading':
      return '‘민감한 말 돌려 말하기’ 설정을 확인한 뒤 다시 저장해 주세요.';
    case 'diary_empty':
      return '일기 내용을 한 줄 이상 적어 주세요.';
    case 'diary_saved_close_failed':
      return '일기는 저장했어요. 연결을 확인한 뒤 대화 마치기를 다시 눌러 주세요.';
    case 'diary_saved_source_stale':
      return '일기는 저장했어요. 대화 내용이 바뀌었으니 다음 대화에서 참고하려면 일기를 다시 만들어 주세요.';
    case 'diary_already_confirmed':
    case 'diary_draft_not_found':
    case 'stale_diary_revision':
    case 'stale_conversation_revision':
      return '대화 내용이 바뀌었어요. 대화에서 일기를 다시 만들어 주세요.';
    case 'confirmation_required':
      return '수정한 내용에서 인물을 구분하기 어려워요. 표현을 다시 적어 주세요.';
    case 'unmasked_contact':
    case 'generated_token_not_allowed':
    case 'invalid_conversation_reply':
    case 'invalid_conversation_refs':
      return '개인정보를 확인할 수 없어 일기 처리를 멈췄어요.';
    default:
      return '일기를 처리하지 못했어요. 연결을 확인하고 다시 시도해 주세요.';
  }
}

function record(
  sessionId: string,
  response: DiaryResponse,
  date: Date,
  pendingClose: boolean,
): DiaryRecord {
  return {
    entry: {
      id: sessionId,
      date,
      status: response.status,
      sourceCount: response.source_request_ids.length,
      sourceReview: {
        draftId: response.draft_id,
        draftRevision: response.draft_revision,
        sourceRevision: response.source_revision,
        requestIds: response.source_request_ids,
      },
      body: response.restored_text,
      masked: { body: response.masked_text },
      restored: response.restored_spans.map(({ type, start, end, token }) => ({
        type: type === 'ORGANIZATION' ? 'ORG' : type,
        start,
        end,
        sentAs: token,
      })),
    },
    response,
    pendingClose,
  };
}

export function DiaryWorkflowProvider({ children }: { children: ReactNode }) {
  const {
    review: reviewIdentities,
    beginDispatch,
    dialog,
  } = useDiaryEditReview();
  const [records, setRecords] = useState(new Map<string, DiaryRecord>());
  const [busy, setBusy] = useState(false);
  const [staleDraftId, setStaleDraftId] = useState<string>();
  const [error, setError] = useState<string>();
  const clientRef = useRef<DiaryClient | null>(null);
  const recordsRef = useRef(records);
  const running = useRef<{ key: string; promise: Promise<string> }>(null);
  const generationIds = useRef(new Map<string, string>());
  const saveAttempts = useRef(new Map<string, SaveAttempt>());

  const clearError = useCallback(() => setError(undefined), []);
  const update = useCallback((next: Map<string, DiaryRecord>) => {
    recordsRef.current = next;
    setRecords(next);
  }, []);
  const activate = useCallback(
    (client: DiaryClient) => {
      if (clientRef.current === client) return;
      clientRef.current = client;
      generationIds.current.clear();
      saveAttempts.current.clear();
      setStaleDraftId(undefined);
      update(new Map());
      clearError();
    },
    [clearError, update],
  );
  const remember = useCallback(
    (
      client: DiaryClient,
      sessionId: string,
      response: DiaryResponse,
      date: Date,
      pendingClose = false,
    ) => {
      if (clientRef.current !== client) return;
      const next = new Map(recordsRef.current);
      next.set(sessionId, record(sessionId, response, date, pendingClose));
      update(next);
    },
    [update],
  );
  const run = useCallback(
    (key: string, task: () => Promise<string>): Promise<string> => {
      if (running.current?.key === key) return running.current.promise;
      if (running.current) return Promise.reject(new Error('diary_busy'));

      clearError();
      setBusy(true);
      const promise = Promise.resolve()
        .then(task)
        .catch((cause: unknown) => {
          if (
            key.startsWith('confirm:') &&
            [
              'diary_draft_not_found',
              'diary_already_confirmed',
              'stale_diary_revision',
              'stale_conversation_revision',
              'diary_saved_source_stale',
            ].includes(errorCode(cause))
          )
            setStaleDraftId(key.slice('confirm:'.length));
          if (errorCode(cause) !== 'diary_edit_cancelled')
            setError(diaryError(cause));
          throw cause;
        })
        .finally(() => {
          running.current = null;
          setBusy(false);
        });
      running.current = { key, promise };
      return promise;
    },
    [clearError],
  );
  const refresh = useCallback(
    async (client: DiaryClient) => {
      activate(client);
      const previous = recordsRef.current;
      try {
        const sessions = await client.diarySessions();
        const loaded = await Promise.allSettled(
          sessions.map(async ({ sessionId, createdAt, status, revision }) => {
            const response = await client.diaryView(sessionId);
            let date = previous.get(sessionId)?.entry.date;
            if (!date) {
              let timestamp = createdAt;
              if (timestamp === undefined) {
                const history: Record<string, unknown> =
                  await client.show(sessionId);
                if (typeof history.created_at === 'string')
                  timestamp = history.created_at;
              }
              date = new Date(timestamp ?? Number.NaN);
              if (Number.isNaN(date.getTime()))
                throw new Error('invalid_diary_date');
            }
            const pendingClose =
              status === 'active' &&
              response.status === 'confirmed' &&
              response.source_revision === revision;
            return [
              sessionId,
              record(sessionId, response, date, pendingClose),
            ] as const;
          }),
        );
        if (clientRef.current !== client) return;
        let failed = false;
        const next = new Map(recordsRef.current);
        for (const item of loaded) {
          if (item.status === 'rejected') {
            failed ||= errorCode(item.reason) !== 'diary_draft_not_found';
            continue;
          }
          const [sessionId, loadedRecord] = item.value;
          if (next.get(sessionId) === previous.get(sessionId))
            next.set(sessionId, loadedRecord);
        }
        update(next);
        if (failed) throw new Error('diary_list_failed');
      } catch (cause) {
        if (clientRef.current === client) setError(diaryError(cause));
        throw cause;
      }
    },
    [activate, update],
  );
  const generate = useCallback(
    (client: DiaryClient, sessionId: string, startedAt = new Date()) =>
      run(`generate:${sessionId}`, async () => {
        activate(client);
        const session = (await client.sessions()).find(
          (item) => item.session_id === sessionId,
        );
        if (session?.pending_request_ids.length)
          throw new Error('diary_turn_pending');
        if (!session?.revision) throw new Error('no_diary_material');

        let existing: DiaryResponse | undefined;
        try {
          existing = await client.diaryView(sessionId);
        } catch (cause) {
          if (
            !['diary_draft_not_found', 'stale_diary_revision'].includes(
              errorCode(cause),
            )
          )
            throw cause;
        }
        if (
          existing?.generation_mode === 'ai_diary' &&
          existing.source_revision === session.revision
        ) {
          remember(
            client,
            sessionId,
            existing,
            startedAt,
            existing.status === 'confirmed' && session.status === 'active',
          );
        } else {
          const key = `${sessionId}:${session.revision}`;
          const id = generationIds.current.get(key) ?? localId('diary');
          generationIds.current.set(key, id);
          const generated = await client.diaryGenerate(sessionId, id);
          remember(client, sessionId, generated, startedAt);
          generationIds.current.delete(key);
        }
        setStaleDraftId((id) => (id === sessionId ? undefined : id));
        return sessionId;
      }),
    [activate, remember, run],
  );
  const confirm = useCallback(
    (diaryId: string, body: string) =>
      run(`confirm:${diaryId}`, async () => {
        const client = clientRef.current;
        const saved = recordsRef.current.get(diaryId);
        if (!client || !saved) throw new Error('diary_draft_not_found');

        let response = saved.response;
        if (response.status === 'draft') {
          if (!body.trim()) throw new Error('diary_empty');

          let attempt = saveAttempts.current.get(diaryId);
          if (
            attempt?.draftId !== response.draft_id ||
            attempt.body !== body ||
            attempt.revision !== response.draft_revision
          ) {
            attempt = {
              draftId: response.draft_id,
              revision: response.draft_revision,
              body,
              edited: body === saved.entry.body,
              editId: localId('diary-edit'),
              confirmId: localId('diary-confirm'),
            };
            saveAttempts.current.set(diaryId, attempt);
          }
          if (!attempt.edited) {
            try {
              attempt.reviewedEdit ??= await reviewIdentities(
                client,
                diaryId,
                attempt.editId,
                body,
              );
              const reviewedAttempt = attempt;
              response = await client.diaryEdit(
                diaryId,
                response.draft_id,
                response.draft_revision,
                attempt.reviewedEdit.requestId,
                () => beginDispatch(reviewedAttempt),
                attempt.reviewedEdit.sentContent,
              );
            } catch (cause) {
              if (
                !attempt.dispatched ||
                errorCode(cause) === 'stale_registry_prepare_new_request'
              )
                saveAttempts.current.delete(diaryId);
              throw cause;
            }
            attempt.edited = true;
            attempt.revision = response.draft_revision;
            remember(client, diaryId, response, saved.entry.date);
          }
          response = await client.diaryConfirm(
            diaryId,
            response.draft_id,
            response.draft_revision,
            attempt.confirmId,
            response.source_request_ids,
          );
          if (!response.entry_id || response.status !== 'confirmed')
            throw new Error('invalid_conversation_response');
          saveAttempts.current.delete(diaryId);
          remember(client, diaryId, response, saved.entry.date, true);
        }
        if (!response.entry_id)
          throw new Error('invalid_conversation_response');
        try {
          await client.closeDiarySession(
            diaryId,
            response.entry_id,
            response.source_revision,
          );
        } catch (cause) {
          if (
            ['stale_diary_revision', 'stale_conversation_revision'].includes(
              errorCode(cause),
            )
          ) {
            remember(client, diaryId, response, saved.entry.date);
            throw new Error('diary_saved_source_stale', { cause });
          }
          throw new Error('diary_saved_close_failed', { cause });
        }
        remember(client, diaryId, response, saved.entry.date);
        return diaryId;
      }),
    [remember, reviewIdentities, beginDispatch, run],
  );
  const value = useMemo(
    () => ({
      entries: Array.from(records.values(), (item) => item.entry),
      savedDiarySources: new Map(
        Array.from(records.values()).flatMap(({ entry, response }) =>
          response.entry_id ? [[response.entry_id, entry.id] as const] : [],
        ),
      ),
      pendingCloseIds: new Set(
        Array.from(records.values())
          .filter((item) => item.pendingClose)
          .map((item) => item.entry.id),
      ),
      busy,
      staleDraftId,
      error,
      clearError,
      refresh,
      generate,
      confirm,
    }),
    [
      busy,
      clearError,
      confirm,
      error,
      generate,
      records,
      refresh,
      staleDraftId,
    ],
  );
  return (
    <DiaryContext.Provider value={value}>
      {children}
      {dialog}
    </DiaryContext.Provider>
  );
}

export function useDiaryWorkflow() {
  const workflow = useContext(DiaryContext);
  if (!workflow) throw new Error('DiaryWorkflowProvider_missing');
  return workflow;
}
