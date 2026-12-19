import { StyleSheet, Switch, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { Button } from '../components/Button';
import { TopBar } from '../components/TopBar';
import { useSettings } from '../settings/SettingsContext';
import {
  GENERALIZATION_DESCRIPTION,
  GENERALIZATION_LABEL,
} from '../settings/generalizationText';
import { colors, radius, typography } from '../theme/tokens';

export function GeneralizationScreen({ onBack }: { onBack: () => void }) {
  const {
    generalization,
    generalizationReady,
    generalizationError,
    reloadGeneralization,
    setGeneralization,
  } = useSettings();
  return (
    <SafeAreaView style={styles.screen} edges={['top', 'bottom']}>
      <TopBar title={GENERALIZATION_LABEL} onBack={onBack} />
      <View style={styles.content}>
        <View style={styles.card}>
          <View style={styles.row}>
            <Text style={typography.titleSmall}>{GENERALIZATION_LABEL}</Text>
            <Switch
              accessibilityLabel={GENERALIZATION_LABEL}
              value={generalization === true}
              disabled={!generalizationReady}
              onValueChange={setGeneralization}
            />
          </View>
          <Text style={typography.bodyMedium}>
            {GENERALIZATION_DESCRIPTION}
          </Text>
          <Text style={typography.bodyMedium}>
            이름·연락처는 이 설정과 관계없이 항상 가려서 보내요. 바뀐 문장은
            대화의 ‘보낸 내용 보기’에서 확인할 수 있어요.
          </Text>
        </View>
        {generalizationError && (
          <>
            <Text accessibilityRole="alert" style={typography.bodyMedium}>
              {generalizationError}
            </Text>
            <Button
              label="설정 다시 불러오기"
              variant="secondary"
              onPress={reloadGeneralization}
            />
          </>
        )}
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bgCanvas },
  content: { padding: 16, gap: 12 },
  card: {
    gap: 8,
    padding: 14,
    borderRadius: radius.r16,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
});
