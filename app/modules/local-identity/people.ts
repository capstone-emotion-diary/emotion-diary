import type { Entity, MemoryState, MemoryStorage } from './pipeline-types.ts';

type Observation = Entity['observations'][number];
type Mention = Pick<
  Observation,
  'requestId' | 'mentionId' | 'surface' | 'context'
>;
export type DirectoryEntry = {
  id: string;
  name: string;
  token: string;
  type: Entity['type'];
  status: Entity['status'];
  aliases: string[];
  mentions: Mention[];
  editable: boolean;
};

function directory(state: MemoryState, server: string) {
  const servers = state.conversation?.servers;
  const sessions = servers?.[server]?.sessions;
  if (!sessions || !servers) return [];
  const elsewhere = new Set(
    Object.entries(servers).flatMap(([origin, data]) =>
      origin === server ? [] : Object.keys(data.sessions),
    ),
  );
  return state.entities.flatMap((entity) => {
    const mentions = entity.observations.filter(
      (o) =>
        Object.hasOwn(sessions, o.sessionId) && !elsewhere.has(o.sessionId),
    );
    if (!mentions.length) return [];
    const surfaces = new Set(mentions.map((o) => o.surface));
    const local = mentions.length === entity.observations.length;
    const name =
      local || surfaces.has(entity.canonical)
        ? entity.canonical
        : mentions[0].surface;
    return [
      {
        entity,
        local,
        entry: {
          id: entity.id,
          type: entity.type,
          token: entity.token,
          name,
          status: entity.status,
          editable: local,
          aliases: [...surfaces].filter((surface) => surface !== name),
          mentions: mentions.map(
            ({ requestId, mentionId, surface, context }) => ({
              requestId,
              mentionId,
              surface,
              context,
            }),
          ),
        } satisfies DirectoryEntry,
      },
    ];
  });
}

function visibleLinks(state: MemoryState, server: string) {
  const sessions = Object.values(
    state.conversation?.servers[server]?.sessions ?? {},
  );
  return (state.personLinks ?? []).filter((link) =>
    sessions.some((s) => Object.hasOwn(s.outbox, link.requestId)),
  );
}

export async function readDirectory(
  storage: MemoryStorage,
  scope: string,
  server: string,
) {
  const { state } = await storage.read(scope);
  return {
    version: state.entityRevision,
    entries: directory(state, server).map((row) => row.entry),
    links: visibleLinks(state, server),
  };
}

export type DirectoryDecision =
  | { action: 'unlink'; requestId: string; right: string }
  | { action: 'confirm' }
  | { action: 'split'; requestId: string; mentionId: string };

/** New tokens apply to future messages. Previously finalized payloads and session bindings keep their identity. */
export async function reviewDirectoryEntry(
  storage: MemoryStorage,
  scope: string,
  server: string,
  entityId: string,
  version: number,
  decision: DirectoryDecision,
  uuid: () => string,
) {
  const { state, revision } = await storage.read(scope);
  if (decision.action === 'unlink') {
    const link = visibleLinks(state, server).find(
      (l) =>
        l.left === entityId &&
        l.right === decision.right &&
        l.requestId === decision.requestId,
    );
    if (version !== state.entityRevision || !link)
      throw new Error('directory_changed');
    state.personLinks = state.personLinks!.filter((l) => l !== link);
    state.entityRevision++;
    if (!(await storage.compareAndSwap(scope, revision, state)))
      throw new Error('directory_changed');
    return;
  }
  const row = directory(state, server).find(
    ({ entity }) => entity.id === entityId,
  );
  if (
    version !== state.entityRevision ||
    !row?.local ||
    row.entity.status !== 'provisional'
  )
    throw new Error('directory_changed');
  const entity = row.entity;
  if (decision.action === 'confirm') {
    entity.status = 'confirmed';
    for (const alias of entity.aliases) alias.source = 'user_confirmed';
    for (const observation of entity.observations)
      observation.source = 'user_confirmed';
  } else {
    const selected = entity.observations.find(
      (o) =>
        o.mentionId === decision.mentionId &&
        o.requestId === decision.requestId,
    );
    if (
      !selected ||
      entity.observations.length < 2 ||
      !['PERSON', 'ORGANIZATION'].includes(entity.type)
    )
      throw new Error('invalid_directory_split');
    const next = (state.counters[entity.type] ?? 0) + 1;
    const prefix = entity.type === 'ORGANIZATION' ? 'ORG' : 'PERSON';
    const token = `[${prefix}_${String(next).padStart(3, '0')}]`;
    if (state.entities.some((e) => e.token === token))
      throw new Error('invalid_registry_counter');
    const newId = uuid();
    if (state.entities.some((e) => e.id === newId))
      throw new Error('invalid_directory_split');
    state.counters[entity.type] = next;
    entity.observations = entity.observations.filter((o) => o !== selected);
    const retained = new Set([
      entity.canonical,
      ...entity.observations.map((o) => o.surface),
    ]);
    entity.aliases = entity.aliases.filter(
      (a) => retained.has(a.surface) || a.source === 'user_confirmed',
    );
    state.entities.push({
      id: newId,
      token,
      type: entity.type,
      canonical: selected.surface,
      label: selected.evidence || selected.surface,
      status: 'confirmed',
      aliases: [{ surface: selected.surface, source: 'user_confirmed' }],
      observations: [{ ...selected, source: 'user_confirmed' }],
    });
  }
  state.entityRevision++;
  if (!(await storage.compareAndSwap(scope, revision, state)))
    throw new Error('directory_changed');
}
