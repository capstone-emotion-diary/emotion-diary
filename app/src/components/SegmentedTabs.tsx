import { Pressable, StyleSheet, Text, View } from 'react-native';

import { colors, radius, typography } from '../theme/tokens';

type SegmentedTabsProps<Key extends string> = {
  tabs: { key: Key; label: string }[];
  value: Key;
  onChange: (key: Key) => void;
};

// Figma SegmentedTabs 컴포넌트: 일기 탭의 보기 방식 전환(모아보기/달력).
export function SegmentedTabs<Key extends string>({
  tabs,
  value,
  onChange,
}: SegmentedTabsProps<Key>) {
  return (
    <View accessibilityRole="tablist" style={styles.track}>
      {tabs.map((tab) => {
        const selected = tab.key === value;
        return (
          <Pressable
            key={tab.key}
            accessibilityRole="tab"
            accessibilityState={{ selected }}
            onPress={() => onChange(tab.key)}
            style={[styles.tab, selected && styles.selected]}
          >
            <Text
              style={
                selected
                  ? [typography.bodyStrong, styles.selectedLabel]
                  : [typography.bodyMedium, styles.label]
              }
            >
              {tab.label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  track: {
    flexDirection: 'row',
    gap: 4,
    padding: 4,
    borderRadius: radius.full,
    backgroundColor: colors.bgSubtle,
  },
  tab: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 8,
    borderRadius: radius.full,
  },
  selected: {
    backgroundColor: colors.bgSurface,
    boxShadow: '0px 1px 3px rgba(0, 0, 0, 0.08)',
  },
  label: {
    color: colors.textSecondary,
  },
  selectedLabel: {
    color: colors.textPrimary,
  },
});
