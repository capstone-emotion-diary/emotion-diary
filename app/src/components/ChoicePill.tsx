import { Pressable, StyleSheet, Text } from 'react-native';

import { colors, radius, typography } from '../theme/tokens';

type ChoicePillProps = {
  label: string;
  selected: boolean;
  disabled?: boolean;
  onPress: () => void;
};

// Figma ChoicePill 컴포넌트: 여러 선택지 중 하나를 고르는 알약 버튼.
export function ChoicePill({
  label,
  selected,
  onPress,
  disabled = false,
}: ChoicePillProps) {
  return (
    <Pressable
      accessibilityRole="radio"
      aria-checked={selected}
      accessibilityState={{ checked: selected, disabled }}
      disabled={disabled}
      onPress={onPress}
      style={[styles.pill, selected ? styles.on : styles.off]}
    >
      <Text
        style={[
          typography.labelMedium,
          { color: selected ? colors.brandOnContainer : colors.textPrimary },
        ]}
      >
        {label}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  pill: {
    height: 33,
    paddingHorizontal: 12,
    borderRadius: radius.full,
    alignItems: 'center',
    justifyContent: 'center',
  },
  on: {
    backgroundColor: colors.brandPrimaryContainer,
    borderWidth: 1.5,
    borderColor: colors.brandPrimary,
  },
  off: {
    backgroundColor: colors.bgSurface,
    borderWidth: 1,
    borderColor: colors.borderDefault,
  },
});
