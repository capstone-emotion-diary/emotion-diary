import { useRef, useState } from 'react';
import { Keyboard, Pressable, StyleSheet, Text, View } from 'react-native';

import ChevronIcon from '../assets/icons/chevron-right.svg';
import ShieldIcon from '../assets/icons/shield.svg';
import { styleInfo, type ConversationStyle } from '../conversation/styles';
import { useSettings } from '../settings/SettingsContext';
import { colors, radius, typography } from '../theme/tokens';
import { BottomSheet } from './BottomSheet';
import { Button } from './Button';
import { ConversationStyleSheet } from './ConversationStyleSheet';
import { SensitiveControls } from './SensitiveControls';

type Sheet = 'style' | 'privacy';

export function ConversationControls({
  style,
  busy,
  onChange,
}: {
  style: ConversationStyle;
  busy: boolean;
  onChange: (style: ConversationStyle) => Promise<void>;
}) {
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string>();
  const submitting = useRef(false);
  const { sensitiveReady } = useSettings();
  const { Icon, label } = styleInfo(style);

  function open(next: Sheet) {
    Keyboard.dismiss();
    setError(undefined);
    setSheet(next);
  }

  async function apply(next: ConversationStyle) {
    if (busy || submitting.current) return;
    submitting.current = true;
    setSaving(true);
    setError(undefined);
    try {
      await onChange(next);
      setSheet(null);
    } catch (cause) {
      const code = cause instanceof Error ? cause.message : '';
      setError(
        code === 'conversation_busy'
          ? '메시지 처리가 끝난 뒤 다시 시도해 주세요.'
          : '대화 방식을 적용했는지 확인할 수 없어요. 시트를 닫고 현재 방식을 확인해 주세요.',
      );
    } finally {
      submitting.current = false;
      setSaving(false);
    }
  }

  return (
    <>
      <View style={styles.row}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`대화 방식, ${label}`}
          accessibilityState={{ disabled: busy }}
          disabled={busy}
          onPress={() => open('style')}
          style={({ pressed }) => [
            styles.chip,
            styles.mode,
            (busy || pressed) && styles.dim,
          ]}
        >
          <Icon width={18} height={18} color={colors.brandOnContainer} />
          <Text style={[typography.bodyStrong, styles.modeLabel]}>{label}</Text>
          <ChevronIcon
            width={16}
            height={16}
            color={colors.brandOnContainer}
            style={styles.down}
          />
        </Pressable>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="개인정보 보호"
          onPress={() => open('privacy')}
          style={({ pressed }) => [
            styles.chip,
            styles.privacy,
            pressed && styles.dim,
          ]}
        >
          <ShieldIcon width={18} height={18} color={colors.textSecondary} />
          <Text style={[typography.bodyStrong, styles.label]}>
            개인정보 보호
          </Text>
          <ChevronIcon
            width={16}
            height={16}
            color={colors.textSecondary}
            style={styles.down}
          />
        </Pressable>
      </View>
      {sheet === 'style' && (
        <ConversationStyleSheet
          visible
          purpose="change"
          initialStyle={style}
          starting={saving}
          error={error}
          preview={false}
          onCancel={() => {
            if (!submitting.current) setSheet(null);
          }}
          onStart={apply}
        />
      )}
      {sheet === 'privacy' && (
        <BottomSheet visible onClose={() => setSheet(null)}>
          <View style={styles.titleRow}>
            <ShieldIcon width={22} height={22} color={colors.textPrimary} />
            <Text
              accessibilityRole="header"
              style={[typography.titleMedium, styles.label]}
            >
              개인정보 보호
            </Text>
          </View>
          <Text style={[typography.bodyMedium, styles.subtitle]}>
            이 기기에서 쓰는 계정 설정이에요. 다음 메시지와 일기 수정부터
            적용해요.
          </Text>
          <SensitiveControls compact onLeave={() => setSheet(null)} />
          <Button
            label="완료"
            fullWidth
            disabled={!sensitiveReady}
            onPress={() => setSheet(null)}
          />
        </BottomSheet>
      )}
    </>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'stretch',
    gap: 8,
    paddingHorizontal: 16,
    paddingVertical: 4,
  },
  chip: {
    flexDirection: 'row',
    flexShrink: 1,
    gap: 6,
    alignItems: 'center',
    justifyContent: 'center',
    minHeight: 44,
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: radius.full,
  },
  mode: { backgroundColor: colors.brandPrimaryContainer },
  modeLabel: { flexShrink: 1, color: colors.brandOnContainer },
  privacy: {
    backgroundColor: colors.bgSurface,
    borderWidth: 1,
    borderColor: colors.borderDefault,
  },
  label: { flexShrink: 1, color: colors.textPrimary },
  down: { transform: [{ rotate: '90deg' }] },
  dim: { opacity: 0.65 },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  subtitle: { color: colors.textSecondary },
});
