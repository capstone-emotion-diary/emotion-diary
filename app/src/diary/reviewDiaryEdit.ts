import type { Confirmation } from '../../modules/local-identity/pipeline-types';
import { reviewFromSpans } from '../conversation/prepareSendReview.ts';
import {
  applyReview,
  finalizeReview,
  pendingIdentity,
  type ReviewClient,
} from '../conversation/reviewedTurn.ts';
import type {
  SentContent,
  WhoCheck,
  WhoChoice,
} from '../conversation/sendCheck';

export async function reviewDiaryEdit(
  client: ReviewClient,
  sessionId: string,
  requestId: string,
  text: string,
  review: (content: SentContent) => Promise<SentContent>,
  identify: (who: WhoCheck) => Promise<WhoChoice>,
  newId: () => string,
): Promise<string> {
  const initial = await client.prepare(sessionId, requestId, text);
  let content = await review(reviewFromSpans(text, initial.spans).content);
  while (true) {
    const turn = await applyReview(client, initial, content, newId);
    const confirmations: Confirmation[] = [];
    let who = pendingIdentity(turn, confirmations);
    while (who) {
      const choice = await identify(who);
      if (choice.kind === 'not_name') {
        const { partId } = who;
        content = {
          parts: content.parts.map((part) =>
            part.kind === 'mask' && part.id === partId
              ? { kind: 'text', text: part.original }
              : part,
          ),
          items: content.items.filter((item) => item.id !== partId),
        };
        break;
      }
      const mentionId =
        turn.prepared.spans[turn.partIds.indexOf(who.partId)].mentionId;
      confirmations.push(
        choice.kind === 'new'
          ? { mentionId, action: 'new' }
          : { mentionId, action: 'existing', entityId: choice.entityId },
      );
      who = pendingIdentity(turn, confirmations);
    }
    if (!who)
      return (await finalizeReview(client, turn, confirmations)).requestId;
  }
}
