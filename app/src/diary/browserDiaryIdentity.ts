import { assertMaskedContacts } from '../../modules/local-identity/pipeline.ts';
import type { Payload } from '../../modules/local-identity/pipeline-types.ts';
import type { PeopleEntity } from '../people/labels.ts';
import type { RestoredSpan } from './types.ts';

export type BrowserIdentityScope = {
  server: string;
  accountId: string;
};

export type BrowserDiaryIdentity = {
  registryId: string;
  entries: ReadonlyMap<string, string>;
};

export function browserPeople(
  registries: ReadonlyMap<string, BrowserDiaryIdentity['entries']>,
): PeopleEntity[] {
  const people: PeopleEntity[] = [];
  for (const [registry, entries] of registries) {
    for (const [token, name] of entries) {
      people.push({
        id: registry + '/' + token,
        type: token.startsWith('[PERSON_') ? 'PERSON' : 'ORGANIZATION',
        name,
        token,
        status: 'confirmed',
        aliases: [],
      });
    }
  }
  return people;
}

const storeName = 'registry-mappings';
const databaseName = 'emotion-diary.archive-identity.v1';
const tokenPattern = /\[(PERSON|ORG)_[0-9]{3,}\]/g;
const tokenOnly = /^\[(PERSON|ORG)_[0-9]{3,}\]$/;
const idPattern = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/;
const maxFileBytes = 128 * 1024;
const maxEntries = 500;

type StoredMapping = {
  server: string;
  accountId: string;
  registryId: string;
  key: CryptoKey;
  iv: Uint8Array<ArrayBuffer>;
  ciphertext: ArrayBuffer;
};

type ArchiveText = {
  masked_title: string | null;
  masked_text: string;
  allowed_entity_refs: Payload['entity_refs'];
};

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function invalidMapping(): never {
  throw new Error('invalid_browser_identity_file');
}

export function parseBrowserDiaryIdentity(
  raw: string,
  scope: BrowserIdentityScope,
): BrowserDiaryIdentity {
  if (!raw || raw.length > maxFileBytes) return invalidMapping();
  const value: unknown = JSON.parse(raw);
  if (
    !record(value) ||
    Object.keys(value).length !== 5 ||
    value.version !== 1 ||
    typeof value.server_origin !== 'string' ||
    typeof value.account_id !== 'string' ||
    typeof value.registry_id !== 'string' ||
    !idPattern.test(value.registry_id) ||
    !idPattern.test(value.account_id) ||
    !record(value.entries)
  )
    return invalidMapping();

  if (
    value.server_origin !== scope.server ||
    value.account_id !== scope.accountId
  )
    throw new Error('browser_identity_scope_mismatch');

  const pairs = Object.entries(value.entries);
  if (!pairs.length || pairs.length > maxEntries) return invalidMapping();
  const entries = new Map<string, string>();
  for (const [token, name] of pairs) {
    if (
      !tokenOnly.test(token) ||
      typeof name !== 'string' ||
      name.length < 1 ||
      name.length > 120 ||
      name.trim() !== name ||
      !/\p{L}/u.test(name) ||
      /[\p{C}\p{Zl}\p{Zp}\[\]<>@]/u.test(name)
    )
      return invalidMapping();
    assertMaskedContacts(name);
    entries.set(token, name);
  }
  return { registryId: value.registry_id, entries };
}

function allowedNames(refs: ArchiveText['allowed_entity_refs']) {
  return new Set(
    refs.flatMap((ref) => {
      const prefix =
        ref && typeof ref.token === 'string'
          ? tokenOnly.exec(ref.token)?.[1]
          : undefined;
      return (prefix === 'PERSON' && ref.type === 'PERSON') ||
        (prefix === 'ORG' && ref.type === 'ORGANIZATION')
        ? [ref.token]
        : [];
    }),
  );
}

function restoreField(
  value: string,
  allowed: ReadonlySet<string>,
  entries: BrowserDiaryIdentity['entries'],
) {
  let text = '';
  let at = 0;
  const spans: RestoredSpan[] = [];
  for (const match of value.matchAll(tokenPattern)) {
    const [token, prefix] = match;
    const name = allowed.has(token) ? entries.get(token) : undefined;
    if (!name) continue;
    text += value.slice(at, match.index);
    spans.push({
      start: text.length,
      end: text.length + name.length,
      type: prefix === 'PERSON' ? 'PERSON' : 'ORG',
      sentAs: token,
    });
    text += name;
    at = match.index + token.length;
  }
  return { text: text + value.slice(at), spans };
}

export function restoreBrowserDiary(
  row: ArchiveText,
  entries: BrowserDiaryIdentity['entries'],
) {
  const allowed = allowedNames(row.allowed_entity_refs);
  const body = restoreField(row.masked_text, allowed, entries);
  const title = restoreField(row.masked_title ?? '', allowed, entries);
  if (!body.spans.length && !title.spans.length) return undefined;
  return {
    body: body.text,
    title: row.masked_title === null ? undefined : title.text,
    restored: body.spans,
  };
}

export function needsBrowserDiaryIdentity(
  row: ArchiveText,
  entries?: BrowserDiaryIdentity['entries'],
) {
  const allowed = allowedNames(row.allowed_entity_refs);
  return [row.masked_title ?? '', row.masked_text].some((value) =>
    Array.from(value.matchAll(tokenPattern)).some(
      ([token]) => allowed.has(token) && !entries?.has(token),
    ),
  );
}

export function browserDiaryIdentityAvailable() {
  return (
    typeof window !== 'undefined' &&
    window.isSecureContext &&
    Boolean(window.indexedDB && window.crypto?.subtle)
  );
}

export function browserDiaryIdentityChanges() {
  return typeof BroadcastChannel === 'function'
    ? new BroadcastChannel(databaseName)
    : undefined;
}

function additionalData(scope: BrowserIdentityScope, registryId: string) {
  return new TextEncoder().encode(
    JSON.stringify([
      databaseName,
      window.location.origin,
      scope.server,
      scope.accountId,
      registryId,
    ]),
  );
}

async function openDatabase() {
  if (!browserDiaryIdentityAvailable())
    throw new Error('browser_identity_unavailable');
  return new Promise<IDBDatabase>((resolve, reject) => {
    const request = window.indexedDB.open(databaseName, 1);
    request.onupgradeneeded = () => {
      const store = request.result.createObjectStore(storeName, {
        keyPath: ['server', 'accountId', 'registryId'],
      });
      store.createIndex('account', ['server', 'accountId']);
    };
    request.onsuccess = () => {
      request.result.onversionchange = () => request.result.close();
      resolve(request.result);
    };
    request.onerror = () => reject(new Error('browser_identity_storage_error'));
  });
}

async function withStore<Result>(
  mode: IDBTransactionMode,
  run: (store: IDBObjectStore) => () => Result,
) {
  const database = await openDatabase();
  try {
    return await new Promise<Result>((resolve, reject) => {
      const transaction = database.transaction(storeName, mode);
      const result = run(transaction.objectStore(storeName));
      transaction.oncomplete = () => resolve(result());
      transaction.onabort = () =>
        reject(new Error('browser_identity_storage_error'));
    });
  } finally {
    database.close();
  }
}

export async function readBrowserDiaryIdentities(scope: BrowserIdentityScope) {
  const rows = await withStore('readonly', (store) => {
    const request = store
      .index('account')
      .getAll([scope.server, scope.accountId]);
    return () => request.result as StoredMapping[];
  });
  const maps = await Promise.all(
    rows.map(async (row) => {
      try {
        const raw = await window.crypto.subtle.decrypt(
          {
            name: 'AES-GCM',
            iv: row.iv,
            additionalData: additionalData(scope, row.registryId),
          },
          row.key,
          row.ciphertext,
        );
        const mapping = parseBrowserDiaryIdentity(
          new TextDecoder('utf-8', { fatal: true }).decode(raw),
          scope,
        );
        return mapping.registryId === row.registryId ? mapping : undefined;
      } catch {
        return undefined;
      }
    }),
  );
  return new Map(
    maps.flatMap((mapping) =>
      mapping ? [[mapping.registryId, mapping.entries]] : [],
    ),
  );
}

export async function saveBrowserDiaryIdentity(
  scope: BrowserIdentityScope,
  file: File,
) {
  if (!browserDiaryIdentityAvailable())
    throw new Error('browser_identity_unavailable');
  if (file.size < 1 || file.size > maxFileBytes) return invalidMapping();
  const raw = new TextDecoder('utf-8', { fatal: true }).decode(
    await file.arrayBuffer(),
  );
  const mapping = parseBrowserDiaryIdentity(raw, scope);
  const { registryId } = mapping;
  const crypto = window.crypto;
  const key = await crypto.subtle.generateKey(
    { name: 'AES-GCM', length: 256 },
    false,
    ['encrypt', 'decrypt'],
  );
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ciphertext = await crypto.subtle.encrypt(
    { name: 'AES-GCM', iv, additionalData: additionalData(scope, registryId) },
    key,
    new TextEncoder().encode(
      JSON.stringify({
        version: 1,
        server_origin: scope.server,
        account_id: scope.accountId,
        registry_id: registryId,
        entries: Object.fromEntries(mapping.entries),
      }),
    ),
  );
  await withStore('readwrite', (store) => {
    store.put({
      ...scope,
      registryId,
      key,
      iv,
      ciphertext,
    } satisfies StoredMapping);
    return () => undefined;
  });
}

export async function removeBrowserDiaryIdentities(
  scope: BrowserIdentityScope,
) {
  await withStore('readwrite', (store) => {
    const request = store
      .index('account')
      .openCursor(IDBKeyRange.only([scope.server, scope.accountId]));
    request.onsuccess = () => {
      const cursor = request.result;
      if (!cursor) return;
      cursor.delete();
      cursor.continue();
    };
    return () => undefined;
  });
}
