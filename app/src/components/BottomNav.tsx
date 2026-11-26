import type { BottomTabBarProps } from '@react-navigation/bottom-tabs';
import type { FC } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import type { SvgProps } from 'react-native-svg';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import BookIcon from '../assets/icons/book.svg';
import ChatIcon from '../assets/icons/chat.svg';
import UsersIcon from '../assets/icons/users.svg';
import { colors, typography } from '../theme/tokens';

const TABS: Record<string, { label: string; Icon: FC<SvgProps> }> = {
  ChatsTab: { label: '대화', Icon: ChatIcon },
  DiariesTab: { label: '일기', Icon: BookIcon },
  PeopleTab: { label: '인물', Icon: UsersIcon },
};

// Figma BottomNav 컴포넌트: 높이 64, 위쪽 테두리, 아이콘 24 + 라벨.
export function BottomNav({ state, navigation }: BottomTabBarProps) {
  const insets = useSafeAreaInsets();
  return (
    <View
      accessibilityRole="tablist"
      style={[styles.bar, { paddingBottom: insets.bottom }]}
    >
      {state.routes.map((route, index) => {
        const tab = TABS[route.name];
        if (!tab) return null;
        const focused = state.index === index;
        const color = focused ? colors.brandPrimary : colors.textTertiary;
        const onPress = () => {
          const event = navigation.emit({
            type: 'tabPress',
            target: route.key,
            canPreventDefault: true,
          });
          if (!focused && !event.defaultPrevented)
            navigation.navigate(route.name);
        };
        return (
          <Pressable
            key={route.key}
            accessibilityRole="tab"
            accessibilityState={{ selected: focused }}
            accessibilityLabel={tab.label}
            onPress={onPress}
            style={styles.tab}
          >
            <tab.Icon width={24} height={24} color={color} />
            <Text style={[typography.captionStrong, { color }]}>
              {tab.label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    flexDirection: 'row',
    borderTopWidth: 1,
    borderTopColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  tab: {
    flex: 1,
    height: 63,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 2,
  },
});
