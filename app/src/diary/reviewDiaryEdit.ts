import {
  DEFAULT_SENSITIVE,
  policyKey,
  reviewSensitive,
  type SensitiveSettings,
} from '../settings/sensitivePolicy.ts';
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
  reviewedEdit?: PreparedSend;
  dispatched?: boolean;
};

export function startDiaryEditDispatch(
  attempt: DiaryEditDispatch,
  current: SensitiveSettings | undefined,
) {
  if (attempt.dispatched) return;
  if (
    !current ||
    attempt.reviewedEdit?.sentContent.policyKey !== policyKey(current)
  ) {
    throw new Error('privacy_settings_changed');
  }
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
  settings: SensitiveSettings = DEFAULT_SENSITIVE,
  checkPolicy: () => void = () => {},
) {
  const initial = await client.prepare(sessionId, requestId, text);
  const protectedDraft = reviewSensitive(
    reviewFromSpans(text, initial.spans).content,
    settings,
  );
  let content = await review(protectedDraft.content);
  while (true) {
    checkPolicy();
    const checked = reviewSensitive(content, settings);
    if (checked.found) {
      // Releasing a false positive can expose a previously hidden sensitive expression.
      content = await review(checked.content);
      continue;
    }
    content = checked.content;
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
      checkPolicy();
      const received = await finalizeReview(client, turn, confirmations);
      checkPolicy();
      return received;
    }
  }
}
