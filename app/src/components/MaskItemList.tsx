import { Fragment } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import ArrowLeftIcon from '../assets/icons/arrow-left.svg';
import type { MaskItem } from '../conversation/sendCheck';
import { colors, radius, typography } from '../theme/tokens';
import { MaskCover } from './MaskCover';
import { MaskSuggestion } from './MaskSuggestion';

type MaskItemListProps = {
  items: MaskItem[];
  // 02-1: 오른쪽 동작(풀기·바꾸기). 없으면 03처럼 note만 보인다.
  action?: {
    label: (item: MaskItem) => string | undefined;
    onPress: (id: string) => void;
  };
  // 02-1: 놓친 것 같은 후보 줄
  suggestions?: { id: string; text: string }[];
  onMaskSuggestion?: (id: string) => void;
};

// "가릴 항목"(02-1)·"가려진 항목"(03) 목록: 가림 표시 ← 원문 · 동작.
export function MaskItemList({
  items,
  action,
  suggestions = [],
  onMaskSuggestion,
}: MaskItemListProps) {
  return (
    <View style={styles.list}>
      {items.map((item, i) => (
        <Fragment key={item.id}>
          {i > 0 && <View style={styles.divider} />}
          <View style={styles.row}>
            <MaskCover label={item.label} type={item.type} />
            <ArrowLeftIcon width={16} height={16} color={colors.textTertiary} />
            <Text style={[typography.bodyStrong, styles.detail]}>
              {item.detail}
            </Text>
            {action?.label(item) ? (
              <Pressable
                accessibilityRole="button"
                hitSlop={8}
                onPress={() => action.onPress(item.id)}
              >
                <Text style={[typography.labelMedium, styles.action]}>
                  {action.label(item)}
                </Text>
              </Pressable>
            ) : (
              item.note && (
                <Text style={[typography.caption, styles.note]}>
                  {item.note}
                </Text>
              )
            )}
          </View>
        </Fragment>
      ))}
      {suggestions.map((s) => (
        <Fragment key={s.id}>
          <View style={styles.divider} />
          <View style={styles.row}>
            <MaskSuggestion label={s.text} />
            <Text style={[typography.captionStrong, styles.missed]}>
              놓친 것 같아요
            </Text>
            {onMaskSuggestion && (
              <Pressable
                accessibilityRole="button"
                hitSlop={8}
                onPress={() => onMaskSuggestion(s.id)}
              >
                <Text style={[typography.labelMedium, styles.action]}>
                  가리기
                </Text>
              </Pressable>
            )}
          </View>
        </Fragment>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  list: {
    borderRadius: radius.r12,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    overflow: 'hidden',
  },
  divider: {
    height: 1,
    backgroundColor: colors.borderDefault,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingHorizontal: 14,
    paddingVertical: 12,
  },
  detail: {
    flex: 1,
    color: colors.textPrimary,
  },
  action: {
    color: colors.brandPrimary,
  },
  note: {
    color: colors.textTertiary,
  },
  missed: {
    flex: 1,
    color: colors.statusWarning,
  },
});
