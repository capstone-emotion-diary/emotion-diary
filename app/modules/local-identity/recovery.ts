import type {
  MemoryState,
  MemoryStorage,
  RecoveredNames,
} from './pipeline-types.ts';

export type RecoveryOwner = {
  account: string;
  authority: string;
  server: string;
};
const token = /^\[(PERSON|ORG|EMAIL|PHONE)_\d{3,}\]$/;
const id = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}$/;
export const recoveryBinding = (owner: RecoveryOwner) =>
  JSON.stringify([owner.account, owner.authority, owner.server]);

function merge(records: RecoveredNames[]) {
  const groups = new Map<string, RecoveredNames>();
  for (const entry of records) {
    const key = JSON.stringify([
      entry.authority,
      entry.server,
      entry.registryId,
      entry.sessionId,
    ]);
    const group = groups.get(key) ?? { ...entry, names: {} };
    for (const [mark, name] of Object.entries(entry.names)) {
      if (
        !token.test(mark) ||
        !name ||
        name.length > 2200 ||
        /\[(?:PERSON|ORG|PHONE|EMAIL)_/i.test(name) ||
        (Object.hasOwn(group.names, mark) && group.names[mark] !== name)
      )
        throw new Error('backup_binding_conflict');
      group.names[mark] = name;
    }
    groups.set(key, group);
  }
  return [...groups.values()];
}

export function exportNames(state: MemoryState, owner: RecoveryOwner) {
  const entries = (state.recoveredNames ?? []).filter(
    (r) => r.authority === owner.authority && r.server === owner.server,
  );
  const registryId = state.conversation?.registryId;
  const sessions = state.conversation?.servers[owner.server]?.sessions;
  if (registryId && sessions) {
    const entities = new Map(state.entities.map((e) => [e.id, e]));
    for (const [sessionId, session] of Object.entries(sessions)) {
      const names: Record<string, string> = {};
      const used = new Set<string>();
      for (const sent of Object.values(session.outbox)) {
        if (!sent.response) continue;
        const reply =
          typeof sent.response.masked_reply === 'string'
            ? sent.response.masked_reply
            : '';
        for (const mark of (sent.body.message.masked_text + ' ' + reply).match(
          /\[(?:PERSON|ORG|PHONE|EMAIL)_\d{3,}\]/g,
        ) ?? [])
          used.add(mark);
      }
      const sentBindings = Object.fromEntries(
        Object.entries(session.bindings).filter(([mark]) => used.has(mark)),
      );
      const snapshots = [
        sentBindings,
        ...Object.values(session.diaries ?? {}),
        session.confirmedDiary?.bindings ?? {},
        session.confirmedDiary?.displayBindings ?? {},
      ];
      for (const snapshot of snapshots) {
        for (const [mark, binding] of Object.entries(snapshot)) {
          const entity = entities.get(binding.entityId);
          if (!entity || entity.token !== mark)
            throw new Error('invalid_backup_binding');
          if (Object.hasOwn(names, mark) && names[mark] !== binding.canonical)
            throw new Error('backup_binding_conflict');
          names[mark] = binding.canonical;
        }
      }
      if (Object.keys(names).length)
        entries.push({
          registryId,
          sessionId,
          names,
          authority: owner.authority,
          server: owner.server,
        });
    }
  }
  if (!entries.length) throw new Error('empty_backup');
  return JSON.stringify({ version: 1, ...owner, entries: merge(entries) });
}

export async function importNames(
  storage: MemoryStorage,
  owner: RecoveryOwner,
  json: string,
) {
  const input = JSON.parse(json);
  if (
    input?.version !== 1 ||
    input.account !== owner.account ||
    input.authority !== owner.authority ||
    input.server !== owner.server ||
    !Array.isArray(input.entries) ||
    !input.entries.length ||
    input.entries.length > 20000
  )
    throw new Error('invalid_backup');
  const imported: RecoveredNames[] = input.entries.map(
    (entry: RecoveredNames) => {
      if (
        !entry ||
        entry.authority !== owner.authority ||
        entry.server !== owner.server ||
        typeof entry.registryId !== 'string' ||
        !id.test(entry.registryId) ||
        typeof entry.sessionId !== 'string' ||
        !id.test(entry.sessionId) ||
        !entry.names ||
        Array.isArray(entry.names) ||
        typeof entry.names !== 'object' ||
        Object.keys(entry.names).length > 1000 ||
        Object.values(entry.names).some((name) => typeof name !== 'string')
      )
        throw new Error('invalid_backup');
      return {
        registryId: entry.registryId,
        sessionId: entry.sessionId,
        names: entry.names,
        authority: owner.authority,
        server: owner.server,
      };
    },
  );
  const { state, revision } = await storage.read(owner.account);
  state.recoveredNames = merge([...(state.recoveredNames ?? []), ...imported]);
  // A restored directory is read-only. Keep the new device's own token counter, registry, session locks and outbox.
  if (!(await storage.compareAndSwap(owner.account, revision, state)))
    throw new Error('backup_busy');
  return imported.length;
}

export function recoveredDiary(
  records: RecoveredNames[],
  owner: RecoveryOwner,
  row: {
    session_id: string;
    registry_id: string;
    masked_text: string;
    masked_title: string | null;
    allowed_entity_refs: { token: string; type: string }[];
  },
) {
  const record = records.find(
    (r) =>
      r.authority === owner.authority &&
      r.server === owner.server &&
      r.registryId === row.registry_id &&
      r.sessionId === row.session_id,
  );
  if (!record) return;
  const refs = new Map(
    row.allowed_entity_refs.map((ref) => [ref.token, ref.type]),
  );
  const kinds: Record<string, string> = {
    PERSON: 'PERSON',
    ORG: 'ORGANIZATION',
    PHONE: 'PHONE',
    EMAIL: 'EMAIL',
  };
  let complete = true;
  const restored: {
    start: number;
    end: number;
    token: string;
    type: 'PERSON' | 'ORGANIZATION' | 'EMAIL' | 'PHONE';
  }[] = [];
  function restore(text: string, track: boolean) {
    let offset = 0;
    return text.replace(
      /\[(PERSON|ORG|PHONE|EMAIL)_\d{3,}\]/g,
      (mark: string, prefix: string, index: number) => {
        const type = refs.get(mark);
        const name = record!.names[mark];
        if (!name || type !== kinds[prefix]) {
          complete = false;
          return mark;
        }
        if (track)
          restored.push({
            start: index + offset,
            end: index + offset + name.length,
            token: mark,
            type: type as (typeof restored)[number]['type'],
          });
        offset += name.length - mark.length;
        return name;
      },
    );
  }
  const body = restore(row.masked_text, true),
    title = row.masked_title ? restore(row.masked_title, false) : undefined;
  return { body, title, complete, restored };
}
