import type { Entity, MemoryStorage } from './pipeline-types.ts';

export type LocalPerson = {
  id: Entity['id'];
  type: Entity['type'];
  name: string;
  token: Entity['token'];
  status: Entity['status'];
  aliases: string[];
};

function validateOwner(server: string, userId: string) {
  const url = new URL(server);
  if (
    url.origin !== server ||
    (url.protocol !== 'https:' &&
      !(
        url.protocol === 'http:' &&
        ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)
      ))
  )
    throw new Error('invalid_conversation_server');
  if (
    /^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/.exec(userId)?.[0] !== userId ||
    Object.hasOwn(Object.prototype, userId)
  )
    throw new Error('invalid_id');
}

/** User-facing fields only, restricted to local observations from this account's origin. */
export async function readStoredPeople(
  storage: Pick<MemoryStorage, 'read'>,
  server: string,
  userId: string,
): Promise<LocalPerson[]> {
  validateOwner(server, userId);
  const { state } = await storage.read(userId);
  const servers = state.conversation?.servers ?? {};
  const sessions = servers[server]?.sessions;
  if (!sessions) return [];
  const otherSessionIds = new Set(
    Object.entries(servers).flatMap(([origin, entry]) =>
      origin === server ? [] : Object.keys(entry.sessions),
    ),
  );

  return state.entities.flatMap((entity) => {
    const observedHere = entity.observations.filter(
      ({ sessionId }) =>
        Object.hasOwn(sessions, sessionId) && !otherSessionIds.has(sessionId),
    );
    if (!observedHere.length) return [];
    const surfaces = new Set(observedHere.map(({ surface }) => surface));
    const localOnly = observedHere.length === entity.observations.length;
    const localAliases = entity.aliases
      .map(({ surface }) => surface)
      .filter((surface) => surfaces.has(surface));
    // A name or alias learned under another origin should not appear here.
    const name =
      localOnly || surfaces.has(entity.canonical)
        ? entity.canonical
        : localAliases[0];
    if (!name) return [];
    const status = localOnly
      ? entity.status
      : observedHere.some(({ source }) => source !== 'model_predicted')
        ? 'confirmed'
        : 'provisional';
    return [
      {
        id: entity.id,
        type: entity.type,
        name,
        token: entity.token,
        status,
        aliases: localAliases.filter((surface) => surface !== name),
      },
    ];
  });
}
