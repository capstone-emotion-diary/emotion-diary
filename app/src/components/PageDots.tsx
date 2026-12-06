import { StyleSheet, View } from 'react-native';

import { colors, radius } from '../theme/tokens';

type PageDotsProps = {
  step: number;
  total: number;
};

// 온보딩 페이지 위치 표시. step 은 현재 페이지 번호(1부터).
export function PageDots({ step, total }: PageDotsProps) {
  return (
    <View
      style={styles.row}
      accessibilityRole="progressbar"
      accessibilityLabel={`${total}쪽 중 ${step}쪽`}
    >
      {Array.from({ length: total }, (_, i) => (
        <View key={i} style={[styles.dot, i + 1 === step && styles.active]} />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  dot: {
    width: 7,
    height: 7,
    borderRadius: radius.full,
    backgroundColor: colors.borderStrong,
  },
  active: {
    width: 18,
    backgroundColor: colors.brandPrimary,
  },
});
