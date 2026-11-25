import { StyleSheet, Text } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { colors, typography } from '../theme/tokens';

// 10 대화 목록 자리. 화면은 다음 작업에서 구현한다.
export function HomePlaceholderScreen() {
  return (
    <SafeAreaView style={styles.screen}>
      <Text style={[typography.bodyLarge, styles.text]}>
        대화 목록은 준비 중이에요.
      </Text>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.bgCanvas,
  },
  text: {
    color: colors.textSecondary,
  },
});
