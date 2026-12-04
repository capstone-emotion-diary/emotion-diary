import { useState } from 'react';
import { Text, View } from 'react-native';
import { Button } from '../components/Button';
import { ChoicePill } from '../components/ChoicePill';
import { typography } from '../theme/tokens';
import {
  moodLabels,
  monthSummary,
  type DiaryMood,
  type MoodLabel,
} from './mood';
import type { DiaryEntry } from './types';

export function MoodEditor({
  mood,
  revision,
  busy,
  onSave,
}: {
  mood?: DiaryMood | null;
  revision: number;
  busy: boolean;
  onSave: (value: DiaryMood | null, expected: number) => Promise<void>;
}) {
  const [form, setForm] = useState<{
    score?: number;
    label?: MoodLabel;
    revision: number;
  }>();
  const [error, setError] = useState(false);
  async function submit(value: DiaryMood | null) {
    if (!form || busy) return;
    setError(false);
    try {
      await onSave(value, form.revision);
      setForm(undefined);
    } catch {
      setError(true);
    }
  }
  return (
    <View style={{ gap: 8 }}>
      <Text style={typography.titleSmall}>내가 기록한 감정</Text>
      {form ? (
        <>
          <Text>기분 점수 · 1점은 매우 나쁨, 5점은 매우 좋음</Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
            {[1, 2, 3, 4, 5].map((score) => (
              <ChoicePill
                key={score}
                label={score + '점'}
                selected={form.score === score}
                onPress={() => setForm({ ...form, score })}
              />
            ))}
          </View>
          <Text>가장 가까운 감정</Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
            {moodLabels.map((label) => (
              <ChoicePill
                key={label}
                label={label}
                selected={label === form.label}
                onPress={() => setForm({ ...form, label })}
              />
            ))}
          </View>
          {error && (
            <Text accessibilityRole="alert">
              저장하지 못했어요. 일기를 다시 열어 최신 기록을 확인해 주세요.
            </Text>
          )}
          <Button
            label="감정 저장"
            disabled={busy || !form.score || !form.label}
            onPress={() => {
              if (form.score && form.label)
                void submit({ score: form.score, label: form.label });
            }}
          />
          {mood && (
            <Button
              variant="ghost"
              label="감정 기록 지우기"
              disabled={busy}
              onPress={() => void submit(null)}
            />
          )}
          <Button
            variant="secondary"
            label="취소"
            disabled={busy}
            onPress={() => {
              setError(false);
              setForm(undefined);
            }}
          />
        </>
      ) : (
        <>
          <Text>
            {mood
              ? mood.score + ' / 5점 · ' + mood.label
              : '아직 기록하지 않았어요.'}
          </Text>
          <Button
            variant="secondary"
            label={mood ? '감정 수정' : '감정 기록'}
            disabled={busy}
            onPress={() =>
              setForm({ score: mood?.score, label: mood?.label, revision })
            }
          />
        </>
      )}
    </View>
  );
}

export function MonthlyMood({ entries }: { entries: DiaryEntry[] }) {
  const [selected, setSelected] = useState(() => new Date());
  const y = selected.getFullYear(),
    m = selected.getMonth();
  const summary = monthSummary(entries, y, m);
  const move = (delta: number) => setSelected(new Date(y, m + delta, 1));
  return (
    <View style={{ gap: 12 }}>
      <View
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          justifyContent: 'space-between',
        }}
      >
        <Button label="이전 달" variant="ghost" onPress={() => move(-1)} />
        <Text accessibilityRole="header" style={typography.titleSmall}>
          {y}년 {m + 1}월
        </Text>
        <Button label="다음 달" variant="ghost" onPress={() => move(1)} />
      </View>
      {summary.count === 0 ? (
        <Text>이 달에 직접 기록한 감정이 없어요.</Text>
      ) : (
        <>
          <Text style={typography.bodyStrong}>
            평균 기분 {summary.average?.toFixed(1)} / 5점
          </Text>
          <Text>감정을 기록한 일기 {summary.count}개</Text>
          {summary.counts.map(({ label, count }) => (
            <Text key={label}>
              {label} · {count}개
            </Text>
          ))}
        </>
      )}
    </View>
  );
}
