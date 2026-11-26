import { StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { TopBar } from '../components/TopBar';
import { colors, typography } from '../theme/tokens';

type ComingSoonScreenProps = {
  title: string;
  message: string;
  onSettings?: () => void;
};

// 일기·인물 탭 자리. 다음 단계 PR에서 04 일기 목록, 07 인물 목록으로 바꾼다.
export function ComingSoonScreen({
  title,
  message,
  onSettings,
}: ComingSoonScreenProps) {
  return (
    <SafeAreaView style={styles.screen} edges={['top']}>
      <TopBar title={title} onSettings={onSettings} />
      <View style={styles.body}>
        <Text style={[typography.bodyMedium, styles.text]}>{message}</Text>
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: colors.bgCanvas,
  },
  body: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  text: {
    color: colors.textSecondary,
  },
});
