import { StyleSheet, Text, View } from 'react-native';

import { colors, radius, typography } from '../theme/tokens';

type BadgeProps = {
  label: string;
  tone?: 'brand' | 'neutral' | 'warning' | 'success';
};

// Figma Badge 컴포넌트: 작은 알약 모양 라벨.
export function Badge({ label, tone = 'brand' }: BadgeProps) {
  const palette = tones[tone];
  return (
    <View style={[styles.badge, { backgroundColor: palette.bg }]}>
      <Text style={[typography.captionStrong, { color: palette.fg }]}>
        {label}
      </Text>
    </View>
  );
}

const tones = {
  brand: { bg: colors.brandPrimaryContainer, fg: colors.brandOnContainer },
  neutral: { bg: colors.bgSubtle, fg: colors.textSecondary },
  warning: { bg: colors.statusWarningContainer, fg: colors.statusWarning },
  success: { bg: colors.statusSuccessContainer, fg: colors.statusSuccess },
} as const;

const styles = StyleSheet.create({
  badge: {
    alignSelf: 'flex-start',
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: radius.full,
  },
});
