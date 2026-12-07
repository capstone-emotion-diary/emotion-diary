import { StyleSheet, Switch, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { Button } from '../components/Button';
import { TopBar } from '../components/TopBar';
import { useSettings } from '../settings/SettingsContext';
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
      <TopBar title="문장 추상화" onBack={onBack} />
      <View style={styles.content}>
        <View style={styles.card}>
          <View style={styles.row}>
            <Text style={typography.titleSmall}>문장 추상화</Text>
            <Switch
              accessibilityLabel="문장 추상화"
              value={generalization === true}
              disabled={!generalizationReady}
              onValueChange={setGeneralization}
            />
          </View>
          <Text style={typography.bodyMedium}>
            전송 전에 기기 모델이 식별 단서가 있는 표현의 세부사항을 줄여요.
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
