import type { BackgroundConversation } from '../../modules/local-identity/conversation';
import type { Confirmation } from '../../modules/local-identity/pipeline-types';
import type { LinkMention } from '../../modules/local-identity/types';

export type PickIdentity = (
  mention: LinkMention,
) => Promise<Confirmation | null>;

// The same request ID must be used for retries after a transport failure.
export async function sendTurn(
  client: BackgroundConversation,
  sid: string,
  rid: string,
  text: string,
  pick: PickIdentity,
  waiting: () => void,
  active: () => boolean,
) {
  const pending =
    (await client.sessions()).find((s) => s.session_id === sid)
      ?.pending_request_ids ?? [];
  if (pending.length && !pending.includes(rid))
    throw new Error('local_turn_pending');
  const prepared = await client.prepare(sid, rid, text);
  if (!active()) return null;
  if (pending.includes(rid)) {
    waiting();
    return client.send(sid, rid);
  }
  const confirmations: Confirmation[] = [];
  for (const mention of prepared.bundle.mentions) {
    const plan = prepared.plans.find((p) => p.mentionId === mention.mention_id);
    if (plan && plan.action !== 'unresolved') continue;
    const choice = await pick(mention);
    if (!choice || !active()) return null;
    confirmations.push(choice);
  }
  if (!active()) return null;
  waiting();
  return client.finalizeAndSend(sid, rid, confirmations);
}
