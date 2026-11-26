import { Pressable, StyleSheet, Text } from 'react-native';

import { colors, radius, typography } from '../theme/tokens';

type MaskSuggestionProps = {
  label: string;
  // 누르면 02-2 가림 종류 선택을 연다.
  onPress?: () => void;
};

// Figma MaskSuggestion 컴포넌트: 모델이 놓친 것 같은 개인정보 후보.
// 점선 테두리로 "아직 가리지 않음"을 표시한다.
export function MaskSuggestion({ label, onPress }: MaskSuggestionProps) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${label}, 가리지 않은 후보`}
      disabled={!onPress}
      onPress={onPress}
      style={styles.box}
    >
      <Text style={[typography.bodyLarge, styles.text]}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  box: {
    paddingHorizontal: 6,
    paddingVertical: 1,
    borderRadius: radius.r8,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: colors.statusWarning,
    backgroundColor: colors.statusWarningContainer,
  },
  text: {
    color: colors.textPrimary,
  },
});
