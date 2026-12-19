import { StyleSheet, Text, View } from 'react-native';

import ShieldIcon from '../assets/icons/shield.svg';
import { receiptParts } from '../conversation/receiptParts';
import type { SentContent } from '../conversation/sendCheck';
import { keepAll } from '../theme/text';
import { colors, radius, typography } from '../theme/tokens';
import { BottomSheet } from './BottomSheet';
import { Button } from './Button';
import { MaskedText } from './MaskedText';
import { MaskItemList } from './MaskItemList';

type SentContentSheetProps = SentContent & {
  visible: boolean;
  localReview?: boolean;
  onClose: () => void;
};

// 03 보낸 내용 보기 (F3). 01 대화의 "보낸 내용 보기"에서 연다.
// 가린 부분을 누르면 서버에 보낸 값 → 원문 → 가린 표시로 바뀐다(MaskTap).
export function SentContentSheet({
  visible,
  localReview = false,
  parts,
  sourceParts,
  items,
  onClose,
}: SentContentSheetProps) {
  const sentence = receiptParts(parts, sourceParts);
  const changes = sentence.filter((part) => part.kind === 'change');
  return (
    <BottomSheet visible={visible} onClose={onClose}>
      <View style={styles.titleRow}>
        <ShieldIcon width={22} height={22} color={colors.brandPrimary} />
        <Text
          accessibilityRole="header"
          style={[typography.titleMedium, styles.primary]}
        >
          {localReview ? '대화에 보낸 문장' : '서버에 실제로 보낸 문장'}
        </Text>
      </View>
      <Text style={[typography.bodyMedium, styles.secondary, keepAll]}>
        {localReview
          ? '이 기기의 대화에 남은 문장과 가림 결과예요.'
          : '전송 당시의 표현을 보여줘요.'}
      </Text>
      <MaskedText tap parts={sentence} />
      {(items.length > 0 || changes.some((change) => change.after.trim())) && (
        <Text style={[typography.caption, styles.tertiary, keepAll]}>
          전송용 표현을 누르면 이 기기에 저장된 원문을 볼 수 있어요.
        </Text>
      )}
      {changes.length > 0 && (
        <View style={styles.section}>
          <Text
            accessibilityRole="header"
            style={[typography.labelMedium, styles.primary]}
          >
            문장 추상화
          </Text>
          <View style={styles.comparison}>
            {changes.map(({ before, after }, i) => (
              <View key={i} style={[styles.pair, i > 0 && styles.divider]}>
                <View style={styles.row}>
                  <Text style={[typography.captionStrong, styles.label]}>
                    원문
                  </Text>
                  <Text
                    style={[
                      typography.bodyMedium,
                      styles.value,
                      styles.secondary,
                    ]}
                  >
                    {before ? before.trim() || '공백' : '표현 없음'}
                  </Text>
                </View>
                <View style={styles.row}>
                  <Text style={[typography.captionStrong, styles.label]}>
                    전송
                  </Text>
                  <Text
                    style={[
                      typography.bodyStrong,
                      styles.value,
                      styles.sentValue,
                    ]}
                  >
                    {after ? after.trim() || '공백' : '삭제됨'}
                  </Text>
                </View>
              </View>
            ))}
          </View>
        </View>
      )}
      {(items.length > 0 || changes.length === 0) && (
        <Text style={[typography.captionStrong, styles.secondary]}>
          전송 시 확인한 항목
        </Text>
      )}
      {items.length > 0 && <MaskItemList items={items} />}
      {!items.length && !changes.length && (
        <Text style={[typography.bodyMedium, styles.secondary]}>
          확인한 항목이 없어요.
        </Text>
      )}
      <Button fullWidth variant="secondary" label="닫기" onPress={onClose} />
    </BottomSheet>
  );
}

const styles = StyleSheet.create({
  section: { gap: 8 },
  comparison: {
    borderWidth: 1,
    borderColor: colors.borderDefault,
    borderRadius: radius.r12,
  },
  pair: { paddingHorizontal: 14, paddingVertical: 10, gap: 6 },
  divider: { borderTopWidth: 1, borderColor: colors.borderDefault },
  row: { flexDirection: 'row', alignItems: 'baseline', gap: 12 },
  label: { color: colors.textSecondary, minWidth: 30 },
  value: { flex: 1 },
  sentValue: { color: colors.brandOnContainer },
  titleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  primary: {
    color: colors.textPrimary,
  },
  secondary: {
    color: colors.textSecondary,
  },
  tertiary: {
    color: colors.textTertiary,
  },
});
