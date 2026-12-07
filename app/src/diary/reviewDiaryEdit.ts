import type { Confirmation } from '../../modules/local-identity/pipeline-types';
import { reviewFromSpans } from '../conversation/prepareSendReview.ts';
import {
  applyReview,
  finalizeReview,
  pendingIdentity,
  type ReviewClient,
} from '../conversation/reviewedTurn.ts';
import type {
  PreparedSend,
  SentContent,
  WhoCheck,
  WhoChoice,
} from '../conversation/sendCheck';

export type DiaryEditDispatch = {
  reviewedEdit?: PreparedSend & { assertCurrent: () => void };
  dispatched?: boolean;
};

export function startDiaryEditDispatch(attempt: DiaryEditDispatch) {
  if (attempt.dispatched) return;
  if (!attempt.reviewedEdit) throw new Error('invalid_review_source');
  attempt.reviewedEdit.assertCurrent();
  attempt.dispatched = true;
}

export async function reviewDiaryEdit(
  client: ReviewClient,
  sessionId: string,
  requestId: string,
  text: string,
  review: (content: SentContent) => Promise<SentContent>,
  identify: (who: WhoCheck) => Promise<WhoChoice>,
  newId: () => string,
  generalize?: Parameters<typeof finalizeReview>[4],
  assertCurrent: () => void = () => {},
) {
  const initial = await client.prepare(sessionId, requestId, text);
  let content = await review(reviewFromSpans(text, initial.spans).content);
  while (true) {
    assertCurrent();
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
    if (!who) {
      assertCurrent();
      const received = await finalizeReview(
        client,
        turn,
        confirmations,
        false,
        generalize,
      );
      assertCurrent();
      return received;
    }
  }
}
