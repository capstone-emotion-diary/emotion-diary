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
import { Platform } from 'react-native';

import { conversationTransport } from '../../modules/local-identity/conversation';
import { assertMaskedContacts } from '../../modules/local-identity/pipeline';
import type { Payload } from '../../modules/local-identity/pipeline-types';
import { useAuth } from '../auth/AuthContext';
import { localId } from '../conversation/local';
import {
  browserDiaryIdentityAvailable,
  browserPeople,
  browserDiaryIdentityChanges,
  needsBrowserDiaryIdentity,
  readBrowserDiaryIdentities,
  removeBrowserDiaryIdentities,
  restoreBrowserDiary,
  saveBrowserDiaryIdentity,
  type BrowserDiaryIdentity,
} from './browserDiaryIdentity';
import type { DiaryEntry } from './types';

type ArchiveRow = {
  entry_id: string;
  session_id: string;
  registry_id: string;
  masked_title: string | null;
  masked_text: string;
  allowed_entity_refs: Payload['entity_refs'];
  source_request_ids: string[];
  created_at: string;
  started_at?: string;
  revision: number;
  status: 'confirmed' | 'stale';
};

export type ArchivedDiary = {
  row: ArchiveRow;
  entry: DiaryEntry;
  canEdit: boolean;
  onOriginDevice: boolean;
  canRestoreAll: boolean;
};

type Change = { title: string; body: string };
type MaskedChange = { title?: Payload | null; message?: Payload };
type BrowserIdentities = ReadonlyMap<string, BrowserDiaryIdentity['entries']>;
type BrowserIdentityControls = {
  available: boolean;
  hasMappings: boolean;
  people: ReturnType<typeof browserPeople>;
  missing: boolean;
  busy: boolean;
  importFile: (file: File) => Promise<void>;
  forget: () => Promise<void>;
};
type ArchiveValue = {
  diaries: ArchivedDiary[];
  loaded: boolean;
  deletedSessions: ReadonlySet<string>;
  busy: boolean;
  error?: string;
  browserIdentity?: BrowserIdentityControls;
  refresh: () => Promise<void>;
  refreshEntry: (id: string) => Promise<void>;
  update: (id: string, revision: number, change: Change) => Promise<void>;
  remove: (id: string, revision: number) => Promise<void>;
};

const ArchiveContext = createContext<ArchiveValue | null>(null);
const idPattern = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/;

function parseRow(value: unknown): ArchiveRow {
  if (!value || typeof value !== 'object')
    throw new Error('invalid_diary_archive');
  const row = value as Partial<ArchiveRow>;
  if (
    typeof row.entry_id !== 'string' ||
    !idPattern.test(row.entry_id) ||
    typeof row.session_id !== 'string' ||
    !idPattern.test(row.session_id) ||
    typeof row.registry_id !== 'string' ||
    (row.registry_id.length > 0 && !idPattern.test(row.registry_id)) ||
    (row.masked_title !== null && typeof row.masked_title !== 'string') ||
    typeof row.masked_text !== 'string' ||
    !Array.isArray(row.allowed_entity_refs) ||
    !Array.isArray(row.source_request_ids) ||
    !row.source_request_ids.every(
      (id) => typeof id === 'string' && idPattern.test(id),
    ) ||
    typeof row.created_at !== 'string' ||
    !Number.isFinite(Date.parse(row.started_at ?? row.created_at)) ||
    typeof row.revision !== 'number' ||
    !Number.isSafeInteger(row.revision) ||
    (row.status !== 'confirmed' && row.status !== 'stale')
  ) {
    throw new Error('invalid_diary_archive');
  }
  assertMaskedContacts(row.masked_text);
  if (row.masked_title) assertMaskedContacts(row.masked_title);
  return row as ArchiveRow;
}

function archiveError(cause: unknown) {
  switch (cause instanceof Error ? cause.message : '') {
    case 'http_status_401':
      return '로그인이 만료됐어요. 다시 로그인해 주세요.';
    case 'stale_diary_revision':
    case 'http_status_409':
      return '일기가 변경되었어요. 목록에서 다시 불러와 주세요.';
    case 'confirmation_required':
      return '수정한 내용에서 인물을 구분하기 어려워요. 표현을 다시 적어 주세요.';
    case 'http_status_422':
    case 'http_status_400':
      return '일기 제목과 본문을 확인해 주세요.';
    default:
      return '일기 처리에 실패했어요. 연결을 확인하고 다시 시도해 주세요.';
  }
}

export function DiaryArchiveProvider({ children }: { children: ReactNode }) {
  const { session, openConversation } = useAuth();
  const [diaries, setDiaries] = useState<ArchivedDiary[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [deletedSessions, setDeletedSessions] = useState<ReadonlySet<string>>(
    new Set(),
  );
  const published = useRef(new Set<string>());
  const retry = useRef<{
    key: string;
    requestId: string;
    updates?: MaskedChange;
  }>(undefined);
  const rememberDeleted = useCallback((ids: string[]) => {
    if (ids.length)
      setDeletedSessions((previous) => new Set([...previous, ...ids]));
  }, []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const mutation = useRef(false);
  const version = useRef(0);
  const account = session?.kind === 'account' ? session : null;
  const browserScope = useMemo(
    () =>
      Platform.OS === 'web' && account
        ? { server: account.server, accountId: account.user.id }
        : undefined,
    [account],
  );
  const browserAvailable = !!browserScope && browserDiaryIdentityAvailable();
  const [browserIdentities, setBrowserIdentities] = useState<BrowserIdentities>(
    () => new Map(),
  );
  const [browserBusy, setBrowserBusy] = useState(false);
  const browserMutation = useRef(false);
  const browserRevision = useRef(0);
  const browserChanges = useRef<BroadcastChannel>(undefined);

  useEffect(() => {
    if (!browserScope || !browserAvailable) return;
    let active = true;
    const scope = browserScope;
    function load() {
      if (browserMutation.current) return;
      const current = ++browserRevision.current;
      void readBrowserDiaryIdentities(scope)
        .then((stored) => {
          if (active && current === browserRevision.current)
            setBrowserIdentities(stored);
        })
        .catch(() => {});
    }
    load();
    window.addEventListener('focus', load);
    const changes = browserDiaryIdentityChanges();
    changes?.addEventListener('message', load);
    browserChanges.current = changes;
    return () => {
      active = false;
      window.removeEventListener('focus', load);
      changes?.close();
      browserChanges.current = undefined;
    };
  }, [browserAvailable, browserScope]);

  const changeBrowserIdentities = useCallback(
    async (file?: File) => {
      if (!browserScope || !browserAvailable || browserMutation.current)
        throw new Error('browser_identity_unavailable');
      browserMutation.current = true;
      setBrowserBusy(true);
      try {
        if (file) await saveBrowserDiaryIdentity(browserScope, file);
        else await removeBrowserDiaryIdentities(browserScope);
        browserRevision.current++;
        browserChanges.current?.postMessage('changed');
        if (file)
          setBrowserIdentities(await readBrowserDiaryIdentities(browserScope));
        else setBrowserIdentities(new Map());
      } finally {
        browserMutation.current = false;
        setBrowserBusy(false);
      }
    },
    [browserAvailable, browserScope],
  );

  const visibleDiaries = useMemo(() => {
    if (!browserIdentities.size) return diaries;
    return diaries.map((diary) => {
      const entries = browserIdentities.get(diary.row.registry_id);
      const local = entries && restoreBrowserDiary(diary.row, entries);
      return local
        ? {
            ...diary,
            entry: { ...diary.entry, ...local, browserNamesRestored: true },
          }
        : diary;
    });
  }, [browserIdentities, diaries]);
  const browserIdentity = useMemo<BrowserIdentityControls | undefined>(
    () =>
      browserScope
        ? {
            available: browserAvailable,
            hasMappings: browserIdentities.size > 0,
            people: browserPeople(browserIdentities),
            missing: diaries.some(({ row }) =>
              needsBrowserDiaryIdentity(
                row,
                browserIdentities.get(row.registry_id),
              ),
            ),
            busy: browserBusy,
            importFile: (file) => changeBrowserIdentities(file),
            forget: () => changeBrowserIdentities(),
          }
        : undefined,
    [
      browserAvailable,
      browserBusy,
      browserIdentities,
      browserScope,
      changeBrowserIdentities,
      diaries,
    ],
  );
  const request = useMemo(
    () =>
      account
        ? conversationTransport(account.server, account.token)
        : undefined,
    [account],
  );

  const openDevice = useCallback(
    () =>
      Platform.OS === 'android'
        ? openConversation().catch(() => undefined)
        : Promise.resolve(undefined),
    [openConversation],
  );
  const materialize = useCallback(
    async (
      row: ArchiveRow,
      device: Awaited<ReturnType<typeof openDevice>>,
    ): Promise<ArchivedDiary> => {
      const local = await device
        ?.restoreArchivedDiary(
          row.session_id,
          row.registry_id,
          row.status === 'confirmed' ? row.entry_id : undefined,
          row.masked_text,
          row.masked_title,
          row.allowed_entity_refs,
        )
        .catch(() => undefined);
      const complete = local?.complete === true;
      return {
        row,
        canEdit: complete && row.status === 'confirmed',
        onOriginDevice: Boolean(local),
        canRestoreAll: complete,
        entry: {
          id: row.session_id,
          date: new Date(row.started_at ?? row.created_at),
          title: local?.title ?? row.masked_title ?? undefined,
          body: local?.body ?? row.masked_text,
          status: row.status,
          sourceCount: row.source_request_ids.length,
          partialNativeRestore: !!local && !complete,
          restored:
            local?.restored.map((span) => ({
              start: span.start,
              end: span.end,
              sentAs: span.token,
              type: span.type === 'ORGANIZATION' ? 'ORG' : span.type,
            })) ?? [],
        },
      };
    },
    [],
  );

  const refresh = useCallback(async () => {
    if (!request) return;
    const current = ++version.current;
    const response = await request('GET', '/v1/diaries');
    const rows = (response as { entries?: unknown })?.entries;
    if (!Array.isArray(rows)) throw new Error('invalid_diary_archive');
    const device = rows.length ? await openDevice() : undefined;
    const next = await Promise.all(
      rows.map((row) => materialize(parseRow(row), device)),
    );
    if (current === version.current && !mutation.current) {
      const keys = new Set(next.map(({ row }) => row.session_id));
      rememberDeleted([...published.current].filter((id) => !keys.has(id)));
      published.current = keys;
      setDiaries(next);
      setLoaded(true);
    }
  }, [materialize, openDevice, rememberDeleted, request]);

  const refreshEntry = useCallback(
    async (id: string) => {
      if (!request || !idPattern.test(id)) return;
      const current = version.current;
      setError(undefined);
      try {
        const row = parseRow(await request('GET', '/v1/diaries/' + id));
        if (row.entry_id !== id) throw new Error('invalid_diary_archive');
        const updated = await materialize(row, await openDevice());
        if (version.current === current && !mutation.current)
          setDiaries((items) =>
            items.map((item) => (item.row.entry_id === id ? updated : item)),
          );
      } catch (cause) {
        if (version.current === current) {
          if (cause instanceof Error && cause.message === 'http_status_404') {
            await refresh();
            return;
          } else {
            setError(archiveError(cause));
          }
        }
        throw cause;
      }
    },
    [materialize, openDevice, refresh, request],
  );

  const modify = useCallback(
    async (id: string, revision: number, change?: Change) => {
      const existing = diaries.find(({ row }) => row.entry_id === id);
      if (!request || !existing || mutation.current)
        throw new Error('diary_archive_unavailable');
      mutation.current = true;
      version.current++;
      setBusy(true);
      setError(undefined);
      try {
        const { row, entry, canEdit } = existing;
        if (row.revision !== revision) throw new Error('stale_diary_revision');
        const path = '/v1/diaries/' + row.entry_id;
        const key = JSON.stringify([id, row.revision, change]);
        const attempt =
          retry.current?.key === key
            ? retry.current
            : { key, requestId: localId('archive-change') };
        retry.current = attempt;
        const envelope = {
          request_id: attempt.requestId,
          expected_revision: row.revision,
        };
        if (!change) {
          const response = (await request('DELETE', path, envelope)) as {
            entry_id?: string;
            deleted?: boolean;
          };
          if (response.entry_id !== row.entry_id || response.deleted !== true)
            throw new Error('invalid_diary_archive');
          setDiaries((current) =>
            current.filter((item) => item.row.entry_id !== id),
          );
          rememberDeleted([row.session_id]);
          retry.current = undefined;
          return;
        }
        if (!canEdit || !change.body.trim())
          throw new Error('invalid_diary_archive');
        const device = await openDevice();
        if (!device) throw new Error('diary_archive_unavailable');
        const title = change.title.trim();
        const body = change.body;
        const mask = (text: string) =>
          device.maskArchivedDiaryField(
            row.session_id,
            row.registry_id,
            localId('archive-mask'),
            text,
          );
        let updates = attempt.updates;
        if (!updates) {
          updates = {};
          if (title !== (entry.title ?? ''))
            updates.title = title ? await mask(title) : null;
          if (body !== entry.body) updates.message = await mask(body);
          attempt.updates = updates;
        }
        if (!Object.keys(updates).length) return;
        const updated = parseRow(
          await request('PATCH', path, {
            ...envelope,
            registry_id: row.registry_id,
            ...updates,
          }),
        );
        if (
          updated.entry_id !== row.entry_id ||
          updated.session_id !== row.session_id ||
          updated.registry_id !== row.registry_id
        )
          throw new Error('invalid_diary_archive');
        const saved = await materialize(updated, device);
        retry.current = undefined;
        setDiaries((current) =>
          current.map((item) => (item.row.entry_id === id ? saved : item)),
        );
      } catch (cause) {
        setError(archiveError(cause));
        throw cause;
      } finally {
        setBusy(false);
        mutation.current = false;
      }
    },
    [diaries, materialize, openDevice, rememberDeleted, request],
  );
  const value = useMemo<ArchiveValue>(
    () => ({
      diaries: visibleDiaries,
      loaded,
      deletedSessions,
      busy,
      error,
      browserIdentity,
      refresh,
      refreshEntry,
      update: (id, revision, change) => modify(id, revision, change),
      remove: (id, revision) => modify(id, revision),
    }),
    [
      browserIdentity,
      busy,
      deletedSessions,
      error,
      loaded,
      modify,
      refresh,
      refreshEntry,
      visibleDiaries,
    ],
  );
  return (
    <ArchiveContext.Provider value={value}>{children}</ArchiveContext.Provider>
  );
}

export function useDiaryArchive() {
  const value = useContext(ArchiveContext);
  if (!value) throw new Error('DiaryArchiveProvider_missing');
  return value;
}
