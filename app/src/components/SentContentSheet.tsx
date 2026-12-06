import { StyleSheet, Text, View } from 'react-native';

import ShieldIcon from '../assets/icons/shield.svg';
import type { MaskedPart, MaskItem } from '../conversation/sendCheck';
import { keepAll } from '../theme/text';
import { colors, typography } from '../theme/tokens';
import { BottomSheet } from './BottomSheet';
import { Button } from './Button';
import { MaskedText } from './MaskedText';
import { MaskItemList } from './MaskItemList';

type SentContentSheetProps = {
  visible: boolean;
  localReview?: boolean;
  // 서버에 실제로 보낸 문장(가림 표시 포함)과 가려진 항목
  parts: MaskedPart[];
  items: MaskItem[];
  onClose: () => void;
};

// 03 보낸 내용 보기 (F3). 01 대화의 "보낸 내용 보기"에서 연다.
// 가린 부분을 누르면 가린 표시 → 서버에 보낸 값 → 원문 → 가린 표시로 바뀐다(MaskTap).
export function SentContentSheet({
  visible,
  localReview = false,
  parts,
  items,
  onClose,
}: SentContentSheetProps) {
  return (
    <BottomSheet visible={visible} onClose={onClose}>
      <View style={styles.titleRow}>
        <ShieldIcon width={22} height={22} color={colors.textPrimary} />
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
          : parts.some(
                (part) =>
                  part.kind === 'mask' && part.sensitiveMode === 'notify',
              )
            ? '‘확인 후 원문 보내기’를 선택한 민감표현은 원문 그대로 서버에 전송됐어요.'
            : '보낼 때 확인한 문장이에요.'}
      </Text>
      <MaskedText tap parts={parts} />
      {items.length > 0 && (
        <Text style={[typography.caption, styles.tertiary, keepAll]}>
          가린 부분을 누르면 전송용 표현 → 원문 → 다시 가린 표시 순서로
          바뀌어요.
        </Text>
      )}
      <Text style={[typography.captionStrong, styles.secondary]}>
        전송 시 확인한 항목
      </Text>
      {items.length ? (
        <MaskItemList items={items} />
      ) : (
        <Text style={[typography.bodyMedium, styles.secondary]}>
          확인한 항목이 없어요.
        </Text>
      )}
      <Button fullWidth variant="secondary" label="닫기" onPress={onClose} />
    </BottomSheet>
  );
}

const styles = StyleSheet.create({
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
