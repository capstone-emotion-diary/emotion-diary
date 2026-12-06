import { useState } from 'react';
import {
  Platform,
  Pressable,
  Switch,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import { Button } from './Button';
import { ChoicePill } from './ChoicePill';
import { MaskCover } from './MaskCover';
import ChevronIcon from '../assets/icons/chevron-right.svg';
import { useRequiredModel } from '../settings/ModelDownloadsContext';
import { ModelNotice } from '../settings/ModelNotice';
import {
  useSettings,
  type SensitiveCategory,
  type SensitiveMode,
} from '../settings/SettingsContext';
import { colors, radius, typography } from '../theme/tokens';

type Category = {
  key: SensitiveCategory;
  title: string;
  example: string;
  // 뜻만 남기기를 골랐을 때 서버로 가는 대체 문구.
  meaning: string;
};

const CATEGORIES: readonly Category[] = [
  {
    key: 'health',
    title: '건강·정신건강',
    example: '우울증 약',
    meaning: '약',
  },
  {
    key: 'religion',
    title: '종교·신념',
    example: '○○교회 수련회',
    meaning: '종교 모임',
  },
  {
    key: 'politics',
    title: '정치 성향·노조·정당',
    example: '○○당 집회',
    meaning: '모임 활동',
  },
  {
    key: 'other',
    title: '성생활·범죄경력·유전정보 등',
    example: '범죄경력',
    meaning: '개인적인 일',
  },
];

const MODES: readonly { key: SensitiveMode; label: string }[] = [
  { key: 'mask', label: '가리기' },
  { key: 'meaning', label: '뜻만 남기기' },
  { key: 'notify', label: '확인 후 원문 보내기' },
];

// 08-1 민감정보 처리: 종류마다 서버로 보낼 때 어떻게 바꿀지 고른다.
export function SensitiveControls({
  compact = false,
  onLeave,
}: {
  compact?: boolean;
  onLeave?: () => void;
}) {
  const [expanded, setExpanded] = useState<SensitiveCategory | null>('health');
  const {
    sensitive,
    sensitiveReady,
    generalization,
    generalizationError,
    setGeneralization,
    sensitiveError,
    reloadSensitive,
    setSensitive,
  } = useSettings();
  const missing = useRequiredModel('generalization');
  return (
    <View style={styles.controls}>
      {(sensitiveError || generalizationError) && (
        <View>
          <Text accessibilityRole="alert" style={typography.bodyMedium}>
            {[sensitiveError, generalizationError].filter(Boolean).join(' ')}
          </Text>
          <Button
            label="설정 다시 불러오기"
            variant="secondary"
            onPress={reloadSensitive}
          />
        </View>
      )}
      {CATEGORIES.map((category) => {
        const mode = sensitive[category.key];
        const modeLabel = sensitiveReady
          ? MODES.find((item) => item.key === mode)?.label
          : '불러오는 중';
        const open = !compact || expanded === category.key;
        return (
          <View
            key={category.key}
            style={[styles.card, compact && styles.compactCard]}
          >
            {compact ? (
              <Pressable
                accessibilityRole="button"
                aria-expanded={open}
                accessibilityState={{ expanded: open }}
                accessibilityLabel={`${category.title}, ${modeLabel}`}
                style={styles.row}
                onPress={() => setExpanded(open ? null : category.key)}
              >
                <Text style={[typography.bodyStrong, styles.categoryTitle]}>
                  {category.title}
                </Text>
                <Text style={[typography.captionStrong, styles.example]}>
                  {modeLabel}
                </Text>
                <ChevronIcon
                  width={16}
                  height={16}
                  color={colors.textSecondary}
                  style={{ transform: [{ rotate: open ? '270deg' : '90deg' }] }}
                />
              </Pressable>
            ) : (
              <Text style={[typography.titleSmall, styles.title]}>
                {category.title}
              </Text>
            )}
            {open && (
              <View style={[styles.options, compact && styles.expandedOptions]}>
                {mode === 'notify' ? (
                  <Text style={[typography.caption, styles.example]}>
                    확인하면 서버에 ‘{category.example}’ 그대로 보내요.
                  </Text>
                ) : (
                  <View style={styles.exampleRow}>
                    <Text style={[typography.caption, styles.example]}>
                      {category.example} →
                    </Text>
                    <MaskCover
                      type="SENSITIVE"
                      label={mode === 'mask' ? '[민감정보]' : category.meaning}
                    />
                  </View>
                )}
                <View
                  accessibilityRole="radiogroup"
                  accessibilityLabel={`${category.title} 전송 방식`}
                  style={styles.pills}
                >
                  {MODES.map((item) => (
                    <ChoicePill
                      key={item.key}
                      label={item.label}
                      disabled={!sensitiveReady}
                      selected={sensitiveReady && mode === item.key}
                      onPress={() => {
                        if (sensitiveReady)
                          setSensitive(category.key, item.key);
                      }}
                    />
                  ))}
                </View>
              </View>
            )}
          </View>
        );
      })}
      {!compact && (
        <Text style={[typography.caption, styles.note]}>
          대화와 수정한 일기·기억에서 등록된 표현을 찾아요. 대화에서는 ‘항상
          확인’을 켜면 목록에 없는 단어도 직접 가릴 수 있어요.
        </Text>
      )}
      {Platform.OS === 'android' && (
        <View style={styles.card}>
          <View style={styles.switchRow}>
            <Text style={typography.titleSmall}>문장 추상화</Text>
            <Switch
              accessibilityLabel="문장 추상화"
              value={generalization === true}
              disabled={
                !sensitiveReady ||
                generalization === null ||
                (!!missing && !generalization)
              }
              onValueChange={setGeneralization}
            />
          </View>
          <Text style={typography.bodyMedium}>
            대화에서 식별 단서가 있는 문장의 세부사항을 줄여서 보내요.
          </Text>
          {missing && <ModelNotice group={missing} onLeave={onLeave} />}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  controls: { gap: 10 },
  options: { gap: 6 },
  expandedOptions: { paddingBottom: 10 },
  row: { minHeight: 44, alignItems: 'center', flexDirection: 'row', gap: 6 },
  categoryTitle: { flex: 1, color: colors.textPrimary },
  compactCard: { paddingVertical: 2 },
  card: {
    gap: 6,
    padding: 12,
    borderRadius: radius.r16,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  title: {
    color: colors.textPrimary,
  },
  switchRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  exampleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  example: {
    color: colors.textSecondary,
  },
  pills: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
  note: {
    color: colors.textSecondary,
  },
});
