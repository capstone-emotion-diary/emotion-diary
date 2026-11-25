import {
  NotoSansKR_400Regular,
  NotoSansKR_500Medium,
  NotoSansKR_700Bold,
  useFonts,
} from '@expo-google-fonts/noto-sans-kr';
import { StatusBar } from 'expo-status-bar';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { HomePlaceholderScreen } from './src/screens/HomePlaceholderScreen';
import { LoginScreen } from './src/screens/LoginScreen';
import { OnboardingScreen } from './src/screens/OnboardingScreen';
import { colors } from './src/theme/tokens';

type Route = 'onboarding' | 'login' | 'home';

export default function App() {
  const [fontsLoaded] = useFonts({
    NotoSansKR_400Regular,
    NotoSansKR_500Medium,
    NotoSansKR_700Bold,
  });
  // 화면이 몇 개 없어서 내비게이션 라이브러리 없이 상태로 전환한다.
  // 온보딩을 봤는지는 아직 저장하지 않아 매 실행마다 온보딩부터 시작한다.
  const [route, setRoute] = useState<Route>('onboarding');

  if (!fontsLoaded) {
    return <View style={styles.loading} />;
  }

  return (
    <SafeAreaProvider>
      {route === 'onboarding' && (
        <OnboardingScreen onFinish={() => setRoute('login')} />
      )}
      {route === 'login' && <LoginScreen onLoggedIn={() => setRoute('home')} />}
      {route === 'home' && <HomePlaceholderScreen />}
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
