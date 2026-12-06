import { recoveryAction } from './turnRecovery.ts';
import type { BackgroundConversation } from '../../modules/local-identity/conversation';
import { sentDeviceMasking } from './deviceSentContent.ts';
import type { LocalConversation, LocalMessage } from './local';

type DeviceSession = Awaited<
  ReturnType<BackgroundConversation['deviceSessions']>
>[number];
export function sessionCard(row: DeviceSession): LocalConversation {
  return {
    id: row.id,
    status: row.status,
    style: row.style,
    initialStyle: row.initialStyle,
    startedAt: new Date(row.startedAt ?? 0),
    lastAt: row.lastAt ? new Date(row.lastAt) : undefined,
    undated: !row.startedAt,
    messages: [],
    historyState: 'unloaded',
    pendingCount: row.pending ? 1 : 0,
    closeError: row.closePending,
    diary: row.confirmedDiary ? { status: 'confirmed' } : undefined,
  };
}
function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw Error('invalid_conversation_response');
  return value as Record<string, unknown>;
}
export async function loadDeviceHistory(
  client: BackgroundConversation,
  sid: string,
) {
  const shown = await client.show(sid, true);
  const remote: Record<string, unknown> = shown;
  const outbox = await client.deviceOutbox(sid);
  const byId = new Map(outbox.map((row) => [row.requestId, row]));
  const messages: LocalMessage[] = [];
  let lastAt: Date | undefined;
  if (
    !Array.isArray(remote.turns) ||
    (remote.status !== 'active' && remote.status !== 'closed')
  )
    throw Error('invalid_conversation_response');
  for (const item of remote.turns) {
    const turn = record(item);
    const rid = String(turn.request_id);
    const saved = byId.get(rid);
    if (!saved?.response || typeof turn.restored_reply !== 'string')
      throw Error('unknown_local_turn');
    const sent = saved.review ?? sentDeviceMasking(saved.finalized);
    messages.push({
      id: rid,
      from: 'user',
      text: sent.parts
        .map((p) => (p.kind === 'text' ? p.text : p.label))
        .join(''),
      sentContent: sent,
      masked: sent.items.length > 0,
    });
    const memory = record(saved.response.memory);
    messages.push({
      id: rid + '-reply',
      from: 'ai',
      text: turn.restored_reply,
      memorySources: Array.isArray(memory.sources) ? memory.sources.length : 0,
    });
    if (typeof turn.created_at === 'string') lastAt = new Date(turn.created_at);
  }
  const pending = outbox.find((row) => !row.response);
  if (pending) {
    const sent = pending.review ?? sentDeviceMasking(pending.finalized);
    messages.push({
      id: pending.requestId,
      from: 'user',
      text: sent.parts
        .map((p) => (p.kind === 'text' ? p.text : p.label))
        .join(''),
    });
  }
  const recovery = pending
    ? recoveryAction(
        pending.requestId,
        pending.finalized.payload,
        pending.rejection,
        remote.pending_generation,
      )
    : undefined;
  const startedAt =
    typeof remote.created_at === 'string'
      ? new Date(remote.created_at)
      : undefined;
  return {
    messages,
    style: shown.style,
    status: remote.status as 'active' | 'closed',
    lastAt,
    startedAt,
    pending,
    recovery,
  };
}

export async function reconcileFailedTurn(
  client: BackgroundConversation,
  sid: string,
  requestId: string,
  code: string,
) {
  const queued = (await client.deviceOutbox(sid)).find(
    (turn) => turn.requestId === requestId,
  );
  if (!queued) return { kind: 'notQueued' } as const;
  const recovery = recoveryAction(
    requestId,
    queued.finalized.payload,
    queued.rejection ?? code,
  );
  if (recovery) return { kind: 'rejected', recovery } as const;

  // An interrupted response can already be committed. History replays the
  // identical cached request only after the server confirms its ID and body.
  const history = await loadDeviceHistory(client, sid);
  return { kind: 'history', history } as const;
}
