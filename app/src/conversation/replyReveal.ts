import { graphemeSegments } from 'unicode-segmenter/grapheme';

export type ReplyRevealPlan = {
  endOffsets: number[];
  duration: number;
};

export function createReplyReveal(text: string): ReplyRevealPlan | undefined {
  const endOffsets = Array.from(
    graphemeSegments(text),
    ({ index, segment }) => index + segment.length,
  );
  if (endOffsets.length < 2) return undefined;
  return {
    endOffsets,
    duration: Math.min(2200, (endOffsets.length - 1) * 24),
  };
}

export function revealedReplyEnd(plan: ReplyRevealPlan, elapsed: number) {
  const fraction = Math.max(0, Math.min(1, elapsed / plan.duration));
  return plan.endOffsets[Math.floor(fraction * (plan.endOffsets.length - 1))];
}
