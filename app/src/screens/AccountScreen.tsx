import { useRef, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { useAuth } from '../auth/AuthContext';
import { authErrorText } from '../auth/authClient';
import { Button } from '../components/Button';
import { TopBar } from '../components/TopBar';
import { BrowserDiaryIdentityPanel } from '../diary/BrowserDiaryIdentityPanel';
import { useDiaryArchive } from '../diary/DiaryArchive';
import { colors, radius, typography } from '../theme/tokens';

export function AccountScreen({
  onBack,
  onSignedOut,
}: {
  onBack: () => void;
  onSignedOut?: () => void;
}) {
  const { session, signOut } = useAuth();
  const { browserIdentity } = useDiaryArchive();
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const pending = useRef(false);

  async function logout() {
    if (pending.current) return;
    pending.current = true;
    setSubmitting(true);
    setError('');
    try {
      await signOut();
      onSignedOut?.();
    } catch (cause) {
      setError(authErrorText(cause));
    } finally {
      pending.current = false;
      setSubmitting(false);
    }
  }

  return (
    <SafeAreaView style={styles.screen} edges={['top', 'bottom']}>
      <TopBar title="로그인·계정" onBack={onBack} />
      <ScrollView contentContainerStyle={styles.content}>
        <View style={styles.card}>
          <Text style={[typography.captionStrong, styles.secondary]}>
            {session?.kind === 'account' ? '로그인한 이메일' : '시연 모드'}
          </Text>
          <Text style={[typography.bodyMedium, styles.primary]}>
            {session?.kind === 'account'
              ? session.user.email
              : '시연 화면을 이용 중이에요.'}
          </Text>
        </View>
        {browserIdentity && (
          <View style={styles.card}>
            <BrowserDiaryIdentityPanel />
          </View>
        )}
        {error && (
          <Text
            accessibilityRole="alert"
            style={[typography.caption, styles.error]}
          >
            {error}
          </Text>
        )}
        <Button
          fullWidth
          variant="secondary"
          label={
            session?.kind === 'demo'
              ? '시연 끝내기'
              : submitting
                ? '로그아웃 중…'
                : '로그아웃'
          }
          disabled={!session || submitting}
          onPress={() => void logout()}
        />
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bgCanvas },
  content: { padding: 20, gap: 16 },
  card: {
    padding: 16,
    gap: 6,
    borderRadius: radius.r12,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  primary: { color: colors.textPrimary },
  secondary: { color: colors.textSecondary },
  error: { color: colors.statusDanger },
});
