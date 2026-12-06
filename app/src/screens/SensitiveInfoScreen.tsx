import { ScrollView, StyleSheet, Text } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { SensitiveControls } from '../components/SensitiveControls';
import { TopBar } from '../components/TopBar';
import { colors, typography } from '../theme/tokens';

export function SensitiveInfoScreen({ onBack }: { onBack: () => void }) {
  return (
    <SafeAreaView style={styles.screen} edges={['top', 'bottom']}>
      <TopBar title="민감정보 처리" onBack={onBack} />
      <ScrollView contentContainerStyle={styles.content}>
        <Text style={[typography.bodyMedium, styles.intro]}>
          건강·종교 같은 정보는 이름보다 더 조심해야 해요. 종류마다 서버로 보낼
          때 어떻게 바꿀지 고를 수 있어요.
        </Text>
        <SensitiveControls />
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bgCanvas },
  content: {
    gap: 10,
    paddingHorizontal: 16,
    paddingTop: 12,
    paddingBottom: 24,
  },
  intro: { color: colors.textSecondary },
});
