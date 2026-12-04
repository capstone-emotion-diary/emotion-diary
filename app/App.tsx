import {
  NotoSansKR_400Regular,
  NotoSansKR_500Medium,
  NotoSansKR_700Bold,
  useFonts,
} from '@expo-google-fonts/noto-sans-kr';
import { StatusBar } from 'expo-status-bar';
import { StyleSheet, View } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { AuthProvider, useAuth } from './src/auth/AuthContext';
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

  return (
    <SafeAreaProvider>
      <AuthProvider>
        <AccountWorkspace />
      </AuthProvider>
      <StatusBar style="dark" />
    </SafeAreaProvider>
  );
}

function AccountWorkspace() {
  const { ready, session } = useAuth();
  if (!ready) return <View style={styles.loading} />;
  const accountKey =
    session?.kind === 'account'
      ? `${session.server}/${session.user.id}`
      : (session?.kind ?? 'signed-out');
  return (
    <SettingsProvider
      key={accountKey}
      accountScope={session?.kind === 'account' ? accountKey : undefined}
    >
      <ConversationsProvider>
        <RootNavigator />
      </ConversationsProvider>
    </SettingsProvider>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    backgroundColor: colors.bgCanvas,
  },
});
