export const moodLabels = [
  '기쁨',
  '평온',
  '설렘',
  '슬픔',
  '불안',
  '분노',
  '지침',
  '복합적',
] as const;
export type MoodLabel = (typeof moodLabels)[number];
export type DiaryMood = { score: number; label: MoodLabel };
export function isMood(value: unknown): value is DiaryMood {
  if (!value || typeof value !== 'object') return false;
  const mood = value as Partial<DiaryMood>;
  return (
    typeof mood.score === 'number' &&
    Number.isInteger(mood.score) &&
    mood.score >= 1 &&
    mood.score <= 5 &&
    moodLabels.some((label) => label === mood.label)
  );
}
export function monthSummary(
  entries: { date: Date; mood?: DiaryMood | null }[],
  year: number,
  month: number,
) {
  let count = 0;
  let sum = 0;
  const counts = new Map<MoodLabel, number>();
  for (const { date, mood } of entries) {
    if (!mood || date.getFullYear() !== year || date.getMonth() !== month)
      continue;
    count++;
    sum += mood.score;
    counts.set(mood.label, (counts.get(mood.label) ?? 0) + 1);
  }
  return {
    count,
    average: count ? sum / count : null,
    counts: moodLabels
      .filter((label) => counts.has(label))
      .map((label) => ({ label, count: counts.get(label)! })),
  };
}
