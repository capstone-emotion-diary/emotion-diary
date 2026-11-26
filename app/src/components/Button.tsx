import { Pressable, StyleSheet, Text, type ViewStyle } from 'react-native';

import { colors, radius, typography } from '../theme/tokens';

type ButtonProps = {
  label: string;
  onPress?: () => void;
  variant?: 'primary' | 'secondary' | 'tonal' | 'ghost';
  fullWidth?: boolean;
  disabled?: boolean;
  style?: ViewStyle;
};

// Figma Button 컴포넌트: 높이 48, 모서리 12, 좌우 여백 20.
export function Button({
  label,
  onPress,
  variant = 'primary',
  fullWidth = false,
  disabled = false,
  style,
}: ButtonProps) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [
        styles.base,
        variantStyles[variant],
        fullWidth && styles.fullWidth,
        (pressed || disabled) && styles.dimmed,
        style,
      ]}
    >
      <Text style={[typography.bodyStrong, { color: labelColors[variant] }]}>
        {label}
      </Text>
    </Pressable>
  );
}

const labelColors = {
  primary: colors.textOnPrimary,
  secondary: colors.textPrimary,
  tonal: colors.brandOnContainer,
  ghost: colors.brandPrimary,
} as const;

const styles = StyleSheet.create({
  base: {
    height: 48,
    paddingHorizontal: 20,
    borderRadius: radius.r12,
    alignItems: 'center',
    justifyContent: 'center',
  },
  fullWidth: {
    alignSelf: 'stretch',
  },
  dimmed: {
    opacity: 0.7,
  },
});

const variantStyles = StyleSheet.create({
  primary: {
    backgroundColor: colors.brandPrimary,
  },
  secondary: {
    backgroundColor: colors.bgSurface,
    borderWidth: 1,
    borderColor: colors.borderStrong,
  },
  tonal: {
    backgroundColor: colors.brandPrimaryContainer,
  },
  ghost: {},
});
