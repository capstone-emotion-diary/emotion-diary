import { Pressable, StyleSheet, Text, View } from 'react-native';

import AlertIcon from '../assets/icons/alert.svg';
import {
  diaryTitle,
  formatDiaryDay,
  type DiaryEntry,
  type DiaryStatus,
} from '../diary/types';
import { colors, radius, typography } from '../theme/tokens';
import { Badge } from './Badge';

// 상태별 배지와 달력 점 색.
export const diaryStatusInfo: Record<
  DiaryStatus,
  { label: string; tone: 'brand' | 'warning' | 'success'; dot: string }
> = {
  draft: { label: '초안', tone: 'brand', dot: colors.brandPrimary },
  stale: {
    label: '다시 확정 필요',
    tone: 'warning',
    dot: colors.statusWarning,
  },
  confirmed: { label: '확정됨', tone: 'success', dot: colors.statusSuccess },
};

type DiaryCardProps = {
  entry: DiaryEntry;
  onPress: () => void;
};

// 04 일기 목록·04-1 달력 아래의 일기 카드. 누르면 05 일기 화면으로 간다.
export function DiaryCard({ entry, onPress }: DiaryCardProps) {
  const status = diaryStatusInfo[entry.status];
  const preview = entry.body.replace(/\s+/g, ' ').trim();
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      style={({ pressed }) => [styles.group, pressed && styles.pressed]}
    >
      <View style={styles.card}>
        <View style={styles.head}>
          <Text style={[typography.captionStrong, styles.date]}>
            {formatDiaryDay(entry.date)}
          </Text>
          <Badge tone={status.tone} label={status.label} />
        </View>
        <Text style={[typography.titleSmall, styles.title]}>
          {diaryTitle(entry)}
        </Text>
        <Text numberOfLines={1} style={[typography.bodyMedium, styles.preview]}>
          {preview}
        </Text>
      </View>
      {entry.status === 'stale' && (
        <View style={styles.stale}>
          <AlertIcon width={16} height={16} color={colors.statusWarning} />
          <Text style={[typography.caption, styles.staleText]}>
            확정 뒤 대화가 바뀌어 지금은 기억에 쓰이지 않아요.
          </Text>
          <Text style={[typography.captionStrong, styles.staleAction]}>
            다시 확정
          </Text>
        </View>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  group: { gap: 8 },
  card: {
    gap: 8,
    padding: 16,
    borderRadius: radius.r16,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  pressed: {
    opacity: 0.8,
  },
  head: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  date: {
    flex: 1,
    color: colors.textTertiary,
  },
  title: {
    color: colors.textPrimary,
  },
  preview: {
    color: colors.textSecondary,
  },
  stale: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: radius.r12,
    backgroundColor: colors.statusWarningContainer,
  },
  staleText: {
    flex: 1,
    color: colors.statusWarning,
  },
  staleAction: {
    color: colors.statusWarning,
  },
});
