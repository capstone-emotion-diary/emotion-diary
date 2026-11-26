import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';

import {
  quoted,
  SENSITIVE_CATEGORIES,
  type MaskPick,
} from '../conversation/sendCheck';
import { keepAll } from '../theme/text';
import { colors, radius, typography } from '../theme/tokens';
import { Button } from './Button';
import { MaskCover } from './MaskCover';

type MaskTypePickerProps = {
  // 가릴 단어. 없으면 닫혀 있다.
  word?: string;
  onPick: (pick: MaskPick) => void;
  onSkip: () => void;
};

const TYPES = [
  { type: 'PERSON', label: '사람' },
  { type: 'ORG', label: '기관' },
  { type: 'PHONE', label: '전화' },
  { type: 'EMAIL', label: '이메일' },
  { type: 'ADDRESS', label: '주소' },
] as const;

// 02-2 직접 가리기 · 종류 선택. 02-1 시트 위에 가운데 대화상자로 뜬다.
// 지금 마스킹 모듈이 저장하는 종류는 사람·기관·전화·이메일뿐이다(주소·민감정보는 화면만).
export function MaskTypePicker({ word, onPick, onSkip }: MaskTypePickerProps) {
  return (
    <Modal
      visible={word !== undefined}
      transparent
      animationType="fade"
      statusBarTranslucent
      onRequestClose={onSkip}
    >
      <View style={styles.root}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="닫기"
          style={styles.scrim}
          onPress={onSkip}
        />
        {word !== undefined && (
          <View style={styles.dialog}>
            <Text
              accessibilityRole="header"
              style={[typography.titleSmall, styles.primary]}
            >
              {quoted(word, '을', '를')} 어떻게 가릴까요?
            </Text>
            <Text style={[typography.bodyMedium, styles.secondary, keepAll]}>
              고른 종류로 가려서 보내요. 이 폰에서 같은 단어는 다음부터 자동으로
              가려요.
            </Text>
            <View style={styles.chips}>
              {TYPES.map((t) => (
                <Pressable
                  key={t.type}
                  accessibilityRole="button"
                  accessibilityLabel={`${t.label}(으)로 가리기`}
                  onPress={() => onPick({ type: t.type })}
                >
                  <MaskCover label={t.label} type={t.type} />
                </Pressable>
              ))}
            </View>
            <Text style={[typography.caption, styles.tertiary, keepAll]}>
              사람으로 고르면 &quot;사람 B&quot;처럼 새 표시가 생겨요.
            </Text>
            <View style={styles.sensitive}>
              <Text style={[typography.captionStrong, styles.secondary]}>
                민감정보 · 뜻은 남기고 표현만 바꿔요
              </Text>
              <View style={styles.chips}>
                {SENSITIVE_CATEGORIES.map((category) => (
                  <Pressable
                    key={category}
                    accessibilityRole="button"
                    accessibilityLabel={`${category}(으)로 바꾸기`}
                    onPress={() => onPick({ type: 'SENSITIVE', category })}
                  >
                    <MaskCover label={category} type="SENSITIVE" />
                  </Pressable>
                ))}
              </View>
              <Text style={[typography.caption, styles.tertiary, keepAll]}>
                예: &quot;우울증&quot; → &quot;건강 문제&quot;. 처리 방식은
                08-1에서 바꿀 수 있어요.
              </Text>
            </View>
            <Button
              fullWidth
              variant="ghost"
              label="가리지 않고 두기"
              onPress={onSkip}
            />
          </View>
        )}
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    padding: 24,
  },
  scrim: {
    ...StyleSheet.absoluteFill,
    backgroundColor: 'rgba(20, 20, 26, 0.45)',
  },
  dialog: {
    width: '100%',
    maxWidth: 312,
    gap: 12,
    padding: 20,
    borderRadius: radius.r16,
    backgroundColor: colors.bgSurface,
    boxShadow: '0px 8px 24px rgba(0, 0, 0, 0.16)',
  },
  chips: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
  sensitive: {
    gap: 6,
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
