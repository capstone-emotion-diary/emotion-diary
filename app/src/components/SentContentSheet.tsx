import { StyleSheet, Text, View } from 'react-native';

import ShieldIcon from '../assets/icons/shield.svg';
import type { MaskedPart } from '../conversation/sendCheck';
import { wireText } from '../conversation/wireTokens';
import { keepAll } from '../theme/text';
import { colors, radius, typography } from '../theme/tokens';
import { BottomSheet } from './BottomSheet';
import { Button } from './Button';

type SentContentSheetProps = {
  visible: boolean;
  localReview?: boolean;
  // 서버로 나가는 문장. 가린 부분은 전송 값(sent, 예: [PHONE_001])만 보인다.
  parts: MaskedPart[];
  onClose: () => void;
};

// 03 보낸 내용 보기 (F3). 01 대화의 "보낸 내용 보기"에서 연다.
// 서버로 나가는 한 줄만 보여 준다. 원문은 이 시트에 나오지 않는다.
export function SentContentSheet({
  visible,
  localReview = false,
  parts,
  onClose,
}: SentContentSheetProps) {
  return (
    <BottomSheet visible={visible} onClose={onClose}>
      <View style={styles.titleRow}>
        <ShieldIcon width={22} height={22} color={colors.brandPrimary} />
        <Text
          accessibilityRole="header"
          style={[typography.titleMedium, styles.primary]}
        >
          {localReview ? '서버로 나가는 문장' : '서버에 실제로 보낸 문장'}
        </Text>
      </View>
      <Text style={[typography.bodyMedium, styles.secondary, keepAll]}>
        {localReview
          ? '서버에는 아래 모양으로 나가요. 이 대화는 아직 서버에 연결되지 않아 이 기기에만 있어요.'
          : '가림 표시가 서버에 전송된 형태예요. 가려진 부분의 원문과 대응표는 이 기기에 남아요.'}
      </Text>
      <View accessibilityLabel="전송 문장" style={styles.wire}>
        <Text
          selectable
          style={[typography.bodyMedium, styles.primary, keepAll]}
        >
          {wireText(parts)}
        </Text>
      </View>
      <Button fullWidth variant="secondary" label="닫기" onPress={onClose} />
    </BottomSheet>
  );
}

const styles = StyleSheet.create({
  wire: {
    padding: 12,
    borderRadius: radius.r8,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSubtle,
  },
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
});
