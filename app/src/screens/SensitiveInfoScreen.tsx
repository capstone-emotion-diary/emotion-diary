import {
  Platform,
  Switch,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { Button } from '../components/Button';
import { ChoicePill } from '../components/ChoicePill';
import { MaskCover } from '../components/MaskCover';
import { TopBar } from '../components/TopBar';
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
export function SensitiveInfoScreen({ onBack }: { onBack: () => void }) {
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
    <SafeAreaView style={styles.screen} edges={['top', 'bottom']}>
      <TopBar title="민감정보 처리" onBack={onBack} />
      <ScrollView contentContainerStyle={styles.content}>
        <Text style={[typography.bodyMedium, styles.intro]}>
          건강·종교 같은 정보는 이름보다 더 조심해야 해요. 종류마다 서버로 보낼
          때 어떻게 바꿀지 고를 수 있어요.
        </Text>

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
          return (
            <View key={category.key} style={styles.card}>
              <Text style={[typography.titleSmall, styles.title]}>
                {category.title}
              </Text>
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
                      if (sensitiveReady) setSensitive(category.key, item.key);
                    }}
                  />
                ))}
              </View>
            </View>
          );
        })}
        <Text style={[typography.caption, styles.note]}>
          대화와 수정한 일기·기억에서 등록된 표현을 찾아요. 대화에서는 ‘항상
          확인’을 켜면 목록에 없는 단어도 직접 가릴 수 있어요.
        </Text>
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
              대화에서 식별 단서가 있는 문장의 세부사항을 줄여요. 보내기 전에
              결과를 확인할 수 있어요.
            </Text>
            {missing && <ModelNotice group={missing} />}
          </View>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: colors.bgCanvas,
  },
  content: {
    gap: 10,
    paddingHorizontal: 16,
    paddingTop: 12,
    paddingBottom: 24,
  },
  intro: {
    color: colors.textSecondary,
  },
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
