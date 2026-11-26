import {
  NotoSansKR_400Regular,
  NotoSansKR_500Medium,
  NotoSansKR_700Bold,
  useFonts,
} from '@expo-google-fonts/noto-sans-kr';
import { StatusBar } from 'expo-status-bar';
import { StyleSheet, View } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { ConversationsProvider } from './src/conversation/ConversationsContext';
import { RootNavigator } from './src/navigation/RootNavigator';
import { SettingsProvider } from './src/settings/SettingsContext';
import { colors } from './src/theme/tokens';

export default function App() {
  const [fontsLoaded] = useFonts({
    NotoSansKR_400Regular,
    NotoSansKR_500Medium,
    NotoSansKR_700Bold,
  });

  if (!fontsLoaded) {
    return <View style={styles.loading} />;
  }

  // 온보딩을 봤는지는 아직 저장하지 않아 매 실행마다 온보딩부터 시작한다.
  return (
    <SafeAreaProvider>
      <SettingsProvider>
        <ConversationsProvider>
          <RootNavigator />
        </ConversationsProvider>
      </SettingsProvider>
      <StatusBar style="dark" />
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    backgroundColor: colors.bgCanvas,
  },
});
