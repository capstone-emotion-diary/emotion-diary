import type { ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';

import { colors, radius } from '../theme/tokens';

type IconCircleProps = {
  children: ReactNode;
  // hero: 화면 상단 56 사각 아이콘, step: 목록 앞 36 원형 아이콘.
  variant?: 'hero' | 'step';
};

export function IconCircle({ children, variant = 'hero' }: IconCircleProps) {
  return <View style={[styles.base, styles[variant]]}>{children}</View>;
}

const styles = StyleSheet.create({
  base: {
    backgroundColor: colors.brandPrimaryContainer,
    alignItems: 'center',
    justifyContent: 'center',
  },
  hero: {
    width: 52,
    height: 52,
    borderRadius: radius.full,
  },
  step: {
    width: 36,
    height: 36,
    borderRadius: radius.full,
  },
});
