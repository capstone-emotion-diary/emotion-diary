import { Pressable, StyleSheet, Text, View } from 'react-native';

import { colors, radius, typography } from '../theme/tokens';

type CalendarDayProps = {
  // 없으면 빈칸(앞뒤 달 자리)
  day?: number;
  // 그날 일기의 상태 점 색. 없으면 점을 그리지 않는다.
  dotColor?: string;
  selected?: boolean;
  onPress?: () => void;
};

// Figma CalendarDay 컴포넌트: 40×46 날짜 칸. 기본/선택/빈칸.
export function CalendarDay({
  day,
  dotColor,
  selected = false,
  onPress,
}: CalendarDayProps) {
  if (day === undefined) return <View style={styles.cell} />;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected }}
      accessibilityLabel={`${day}일${dotColor ? ', 일기 있음' : ''}`}
      onPress={onPress}
      style={styles.cell}
    >
      <View style={[styles.number, selected && styles.numberSelected]}>
        <Text
          style={
            selected
              ? [typography.bodyStrong, styles.selectedText]
              : [typography.bodyMedium, styles.text]
          }
        >
          {day}
        </Text>
      </View>
      {dotColor && <View style={[styles.dot, { backgroundColor: dotColor }]} />}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  cell: {
    width: 40,
    height: 46,
    alignItems: 'center',
    gap: 3,
    paddingTop: 4,
  },
  number: {
    width: 30,
    height: 30,
    borderRadius: radius.full,
    alignItems: 'center',
    justifyContent: 'center',
  },
  numberSelected: {
    backgroundColor: colors.brandPrimary,
  },
  text: {
    color: colors.textPrimary,
  },
  selectedText: {
    color: colors.textOnPrimary,
  },
  dot: {
    width: 5,
    height: 5,
    borderRadius: radius.full,
  },
});
