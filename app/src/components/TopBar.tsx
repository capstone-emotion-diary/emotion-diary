import { Pressable, StyleSheet, Text, View } from 'react-native';

import ArrowLeftIcon from '../assets/icons/arrow-left.svg';
import SettingsIcon from '../assets/icons/settings.svg';
import { colors, typography } from '../theme/tokens';

type TopBarProps = {
  title: string;
  // 있으면 왼쪽에 뒤로가기 버튼을 둔다.
  onBack?: () => void;
  // 있으면 오른쪽에 설정 버튼을 둔다.
  onSettings?: () => void;
};

// Figma TopBar 컴포넌트: 높이 56, 좌우 여백 16.
export function TopBar({ title, onBack, onSettings }: TopBarProps) {
  return (
    <View style={styles.bar}>
      {onBack && (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="뒤로"
          hitSlop={8}
          onPress={onBack}
          style={styles.icon}
        >
          <ArrowLeftIcon width={24} height={24} color={colors.textPrimary} />
        </Pressable>
      )}
      <Text
        accessibilityRole="header"
        numberOfLines={1}
        style={[typography.titleMedium, styles.title]}
      >
        {title}
      </Text>
      {onSettings && (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="설정"
          hitSlop={8}
          onPress={onSettings}
          style={styles.icon}
        >
          <SettingsIcon width={24} height={24} color={colors.textPrimary} />
        </Pressable>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    height: 56,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingHorizontal: 16,
  },
  icon: {
    width: 28,
    height: 28,
    alignItems: 'center',
    justifyContent: 'center',
  },
  title: {
    flex: 1,
    color: colors.textPrimary,
  },
});
