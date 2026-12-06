import type { FC } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import type { SvgProps } from 'react-native-svg';

import { colors, radius, typography } from '../theme/tokens';

type StyleOptionProps = {
  title: string;
  description: string;
  Icon: FC<SvgProps>;
  selected: boolean;
  disabled?: boolean;
  onPress: () => void;
};

// Figma StyleOption 컴포넌트: 대화 방식 하나를 고르는 라디오 카드.
export function StyleOption({
  title,
  description,
  Icon,
  selected,
  disabled = false,
  onPress,
}: StyleOptionProps) {
  return (
    <Pressable
      accessibilityRole="radio"
      aria-checked={selected}
      accessibilityState={{ checked: selected, disabled }}
      disabled={disabled}
      accessibilityLabel={title}
      accessibilityHint={description.replace('\n', ' ')}
      onPress={onPress}
      style={[styles.card, selected ? styles.cardOn : styles.cardOff]}
    >
      <View style={[styles.icon, selected ? styles.iconOn : styles.iconOff]}>
        <Icon width={22} height={22} color={colors.textPrimary} />
      </View>
      <View style={styles.text}>
        <Text style={[typography.bodyStrong, styles.title]}>{title}</Text>
        <Text style={[typography.caption, styles.description]}>
          {description}
        </Text>
      </View>
      <View style={[styles.radio, selected ? styles.radioOn : styles.radioOff]}>
        {selected && <View style={styles.dot} />}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 73,
    paddingVertical: 9,
    paddingHorizontal: 12,
    borderRadius: radius.r12,
  },
  cardOff: {
    backgroundColor: colors.bgSurface,
    borderWidth: 1,
    borderColor: colors.borderDefault,
  },
  cardOn: {
    backgroundColor: colors.brandPrimaryContainer,
    borderWidth: 1.5,
    borderColor: colors.brandPrimary,
  },
  icon: {
    width: 36,
    height: 36,
    borderRadius: radius.full,
    alignItems: 'center',
    justifyContent: 'center',
  },
  iconOff: {
    backgroundColor: colors.bgSubtle,
  },
  iconOn: {
    backgroundColor: colors.bgSurface,
  },
  text: {
    flex: 1,
    gap: 2,
  },
  title: {
    color: colors.textPrimary,
  },
  description: {
    color: colors.textSecondary,
  },
  radio: {
    width: 18,
    height: 18,
    borderRadius: radius.full,
    alignItems: 'center',
    justifyContent: 'center',
  },
  radioOff: {
    backgroundColor: colors.bgSurface,
    borderWidth: 1.5,
    borderColor: colors.borderStrong,
  },
  radioOn: {
    borderWidth: 1.5,
    borderColor: colors.brandPrimary,
    backgroundColor: colors.bgSurface,
  },
  dot: {
    width: 8,
    height: 8,
    borderRadius: radius.full,
    backgroundColor: colors.brandPrimary,
  },
});
