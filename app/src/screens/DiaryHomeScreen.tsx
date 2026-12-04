import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import ChevronIcon from '../assets/icons/chevron-right.svg';
import { CalendarDay } from '../components/CalendarDay';
import { MonthlyMood } from '../diary/MoodViews';
import { DiaryCard, diaryStatusInfo } from '../components/DiaryCard';
import { SegmentedTabs } from '../components/SegmentedTabs';
import { TopBar } from '../components/TopBar';
import { sameDay, type DiaryEntry, type DiaryStatus } from '../diary/types';
import { colors, radius, typography } from '../theme/tokens';

type DiaryView = 'list' | 'calendar' | 'mood';

type DiaryHomeScreenProps = {
  // 서버 일기 목록. 연결 전에는 빈 배열이다.
  entries: DiaryEntry[];
  moodEntries?: DiaryEntry[];
  onOpen: (id: string) => void;
  onSettings: () => void;
  // 개발 빌드에서만 넘긴다. Figma 가상 예시를 켜고 끈다.
  devSample?: { showing: boolean; toggle: () => void };
};

// 04 일기 목록(모아보기)과 04-1 일기 달력. SegmentedTabs로 바꾼다.
export function DiaryHomeScreen({
  entries,
  moodEntries,
  onOpen,
  onSettings,
  devSample,
}: DiaryHomeScreenProps) {
  const [view, setView] = useState<DiaryView>('list');
  const sorted = [...entries].sort(
    (a, b) => b.date.getTime() - a.date.getTime(),
  );
  return (
    // 아래쪽 안전 영역은 하단 탭 바가 맡는다.
    <SafeAreaView style={styles.screen} edges={['top']}>
      <TopBar title="일기" onSettings={onSettings} />
      <ScrollView style={styles.flex} contentContainerStyle={styles.content}>
        <SegmentedTabs<DiaryView>
          tabs={[
            { key: 'list', label: '모아보기' },
            { key: 'calendar', label: '달력' },
            ...(moodEntries
              ? [{ key: 'mood' as const, label: '감정 통계' }]
              : []),
          ]}
          value={view}
          onChange={setView}
        />
        {view === 'mood' && moodEntries ? (
          <MonthlyMood entries={moodEntries} />
        ) : view === 'list' ? (
          sorted.length === 0 ? (
            <View style={styles.empty}>
              <Text style={[typography.bodyLarge, styles.primary]}>
                아직 일기가 없어요
              </Text>
              <Text style={[typography.bodyMedium, styles.emptyText]}>
                대화를 마치고 일기로 정리하면{'\n'}여기에 모여요.
              </Text>
            </View>
          ) : (
            sorted.map((entry) => (
              <DiaryCard
                key={entry.id}
                entry={entry}
                onPress={() => onOpen(entry.id)}
              />
            ))
          )
        ) : (
          // 예시를 켜고 끌 때 처음 보는 달을 다시 정하도록 key를 바꾼다.
          <DiaryCalendar
            key={sorted[0]?.id ?? 'empty'}
            entries={sorted}
            onOpen={onOpen}
          />
        )}
        {devSample && (
          <Pressable
            accessibilityRole="button"
            onPress={devSample.toggle}
            style={styles.devToggle}
          >
            <Text style={[typography.caption, styles.tertiary]}>
              {devSample.showing
                ? '개발용 예시 닫기'
                : '개발용 예시 보기 (Figma 가상 예시)'}
            </Text>
          </Pressable>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];
const LEGEND: DiaryStatus[] = ['draft', 'stale', 'confirmed'];

// 그 달의 날짜 칸을 주 단위로 나눈다. 앞뒤 빈칸은 undefined.
function monthWeeks(year: number, month: number): (number | undefined)[][] {
  const first = new Date(year, month, 1).getDay();
  const days = new Date(year, month + 1, 0).getDate();
  const cells: (number | undefined)[] = [
    ...Array<undefined>(first).fill(undefined),
    ...Array.from({ length: days }, (_, i) => i + 1),
  ];
  while (cells.length % 7 !== 0) cells.push(undefined);
  const weeks = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}

function DiaryCalendar({
  entries,
  onOpen,
}: {
  entries: DiaryEntry[];
  onOpen: (id: string) => void;
}) {
  // 가장 최근 일기가 있는 달(없으면 이번 달)에서 시작하고, 그 일기 날을 선택해 둔다.
  const start = entries[0]?.date ?? new Date();
  const [month, setMonth] = useState(
    () => new Date(start.getFullYear(), start.getMonth(), 1),
  );
  const [selected, setSelected] = useState<Date | undefined>(entries[0]?.date);
  const year = month.getFullYear();
  const m = month.getMonth();
  const byDay = (day: number) =>
    entries.find((e) => sameDay(e.date, new Date(year, m, day)));
  const picked = selected && entries.find((e) => sameDay(e.date, selected));
  const thisYear = new Date().getFullYear();
  const moveMonth = (delta: number) => {
    const next = new Date(year, m + delta, 1);
    setMonth(next);
    setSelected(
      entries.find(
        ({ date }) =>
          date.getFullYear() === next.getFullYear() &&
          date.getMonth() === next.getMonth(),
      )?.date,
    );
  };

  return (
    <>
      <View style={styles.calendar}>
        <View style={styles.month}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="이전 달"
            hitSlop={8}
            onPress={() => moveMonth(-1)}
          >
            <ChevronIcon
              width={20}
              height={20}
              color={colors.textPrimary}
              style={styles.flip}
            />
          </Pressable>
          <Text style={[typography.titleSmall, styles.primary]}>
            {year === thisYear ? '' : `${year}년 `}
            {m + 1}월
          </Text>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="다음 달"
            hitSlop={8}
            onPress={() => moveMonth(1)}
          >
            <ChevronIcon width={20} height={20} color={colors.textPrimary} />
          </Pressable>
        </View>
        <View style={styles.week}>
          {WEEKDAYS.map((w) => (
            <View key={w} style={styles.weekday}>
              <Text style={[typography.caption, styles.tertiary]}>{w}</Text>
            </View>
          ))}
        </View>
        {monthWeeks(year, m).map((week, i) => (
          <View key={i} style={styles.week}>
            {week.map((day, j) => {
              const entry = day ? byDay(day) : undefined;
              return (
                <CalendarDay
                  key={j}
                  day={day}
                  dotColor={entry && diaryStatusInfo[entry.status].dot}
                  selected={
                    !!day &&
                    !!selected &&
                    sameDay(selected, new Date(year, m, day))
                  }
                  onPress={() => day && setSelected(new Date(year, m, day))}
                />
              );
            })}
          </View>
        ))}
        <View style={styles.legend}>
          {LEGEND.map((status) => (
            <View key={status} style={styles.legendItem}>
              <View
                style={[
                  styles.legendDot,
                  { backgroundColor: diaryStatusInfo[status].dot },
                ]}
              />
              <Text style={[typography.caption, styles.secondary]}>
                {diaryStatusInfo[status].label}
              </Text>
            </View>
          ))}
        </View>
      </View>
      {picked ? (
        <DiaryCard entry={picked} onPress={() => onOpen(picked.id)} />
      ) : (
        selected && (
          <Text style={[typography.bodyMedium, styles.noDiary]}>
            이 날은 일기가 없어요
          </Text>
        )
      )}
    </>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: colors.bgCanvas,
  },
  flex: {
    flex: 1,
  },
  content: {
    flexGrow: 1,
    gap: 12,
    paddingHorizontal: 16,
    paddingVertical: 12,
  },
  empty: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    paddingVertical: 48,
  },
  emptyText: {
    color: colors.textSecondary,
    textAlign: 'center',
  },
  calendar: {
    gap: 4,
    padding: 12,
    borderRadius: radius.r20,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  month: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 4,
    paddingBottom: 6,
  },
  flip: {
    transform: [{ rotate: '180deg' }],
  },
  week: {
    flexDirection: 'row',
    justifyContent: 'space-between',
  },
  weekday: {
    width: 40,
    height: 20,
    alignItems: 'center',
    justifyContent: 'center',
  },
  legend: {
    flexDirection: 'row',
    justifyContent: 'center',
    gap: 14,
    paddingTop: 6,
  },
  legendItem: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
  },
  legendDot: {
    width: 6,
    height: 6,
    borderRadius: radius.full,
  },
  noDiary: {
    color: colors.textSecondary,
    textAlign: 'center',
    paddingVertical: 12,
  },
  devToggle: {
    alignSelf: 'center',
    paddingVertical: 8,
  },
  primary: {
    color: colors.textPrimary,
  },
  secondary: {
    color: colors.textSecondary,
  },
  tertiary: {
    color: colors.textTertiary,
  },
});
