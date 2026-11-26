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
import { DiaryArchiveProvider } from './src/diary/DiaryArchive';
import { ConversationsProvider } from './src/conversation/ConversationsContext';
import { DiaryWorkflowProvider } from './src/diary/DiaryWorkflow';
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
        <SettingsProvider>
          <AccountWorkspace />
        </SettingsProvider>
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
    <ConversationsProvider key={accountKey}>
      <DiaryWorkflowProvider>
        <DiaryArchiveProvider>
          <RootNavigator />
        </DiaryArchiveProvider>
      </DiaryWorkflowProvider>
    </ConversationsProvider>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    backgroundColor: colors.bgCanvas,
  },
});
