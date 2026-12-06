import { useRef, useState } from 'react';
import {
  Keyboard,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  type TextInput,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import BookIcon from '../assets/icons/book-28.svg';
import LockIcon from '../assets/icons/lock-14-tertiary.svg';
import { useAuth } from '../auth/AuthContext';
import { authErrorText } from '../auth/authClient';
import { Button } from '../components/Button';
import { IconCircle } from '../components/IconCircle';
import { TextField } from '../components/TextField';
import { TopBar } from '../components/TopBar';
import { colors, typography } from '../theme/tokens';

type LoginScreenProps = {
  onLoggedIn?: () => void;
  onSignup: () => void;
  onEnterDemo?: () => void;
};

export function LoginScreen({
  onLoggedIn,
  onSignup,
  onEnterDemo,
}: LoginScreenProps) {
  return (
    <CredentialsScreen
      mode="login"
      onSuccess={onLoggedIn}
      onSignup={onSignup}
      onEnterDemo={onEnterDemo}
    />
  );
}

export function CredentialsScreen({
  mode,
  onSuccess,
  onSignup,
  onBack,
  onEnterDemo,
}: {
  mode: 'login' | 'signup';
  onSuccess?: () => void;
  onSignup?: () => void;
  onBack?: () => void;
  onEnterDemo?: () => void;
}) {
  const { signIn, signUp, serverConfigured, restoreFailed } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const passwordInput = useRef<TextInput>(null);
  const pending = useRef(false);
  const signingUp = mode === 'signup';
  const title = signingUp ? '회원가입' : '로그인';
  const showForm = serverConfigured || !onEnterDemo;
  const canSubmit =
    serverConfigured &&
    !submitting &&
    email.trim().length > 0 &&
    Array.from(password).length >= (signingUp ? 8 : 1);

  async function submit() {
    if (!canSubmit || pending.current) return;
    pending.current = true;
    setSubmitting(true);
    setError('');
    Keyboard.dismiss();
    try {
      await (signingUp ? signUp : signIn)(email, password);
      onSuccess?.();
    } catch (cause) {
      setError(authErrorText(cause));
    } finally {
      setSubmitting(false);
      pending.current = false;
    }
  }

  return (
    <SafeAreaView style={styles.screen} edges={['top', 'bottom']}>
      {onBack && <TopBar title={title} onBack={onBack} />}
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <ScrollView
          style={styles.flex}
          contentContainerStyle={styles.scroll}
          keyboardShouldPersistTaps="handled"
        >
          <View style={styles.body}>
            <IconCircle>
              <BookIcon width={28} height={28} />
            </IconCircle>
            <Text
              accessibilityRole="header"
              style={[typography.titleLarge, styles.title]}
            >
              {signingUp ? '처음 만나서 반가워요' : '다시 만나서 반가워요'}
            </Text>
            <Text style={[typography.bodyLarge, styles.description]}>
              {signingUp
                ? '이메일로 계정을 만들고 오늘의 기록을 시작하세요.'
                : showForm
                  ? '로그인하고 오늘 이야기를 이어가세요.'
                  : '시연 화면에서 준비한 대화와 일기를 볼 수 있어요.'}
            </Text>

            {showForm && (
              <View style={styles.form}>
                <TextField
                  label="이메일"
                  placeholder="name@example.com"
                  value={email}
                  onChangeText={(text) => {
                    setEmail(text);
                    setError('');
                  }}
                  keyboardType="email-address"
                  autoCapitalize="none"
                  returnKeyType="next"
                  onSubmitEditing={() => passwordInput.current?.focus()}
                  autoComplete="email"
                  textContentType="emailAddress"
                  editable={!submitting}
                  maxLength={254}
                />
                <TextField
                  inputRef={passwordInput}
                  returnKeyType="done"
                  label="비밀번호"
                  placeholder={
                    signingUp ? '비밀번호 8자 이상' : '비밀번호 입력'
                  }
                  value={password}
                  onChangeText={(text) => {
                    setPassword(text);
                    setError('');
                  }}
                  secureTextEntry
                  autoCapitalize="none"
                  autoComplete={signingUp ? 'new-password' : 'password'}
                  textContentType={signingUp ? 'newPassword' : 'password'}
                  editable={!submitting}
                  onSubmitEditing={() => void submit()}
                />
                {(error || !serverConfigured || restoreFailed) && (
                  <Text
                    accessibilityRole="alert"
                    style={[typography.caption, styles.error]}
                  >
                    {error ||
                      (!serverConfigured
                        ? '계정에 연결할 서버 주소를 확인해 주세요.'
                        : '저장된 로그인을 확인하지 못했어요. 다시 로그인해 주세요.')}
                  </Text>
                )}
                <Button
                  fullWidth
                  label={
                    submitting ? (signingUp ? '가입 중…' : '로그인 중…') : title
                  }
                  disabled={!canSubmit}
                  onPress={() => void submit()}
                />
                {onSignup && (
                  <View style={styles.signUp}>
                    <Text style={[typography.bodyMedium, styles.description]}>
                      계정이 없나요?
                    </Text>
                    <Pressable
                      accessibilityRole="button"
                      hitSlop={8}
                      disabled={submitting}
                      onPress={onSignup}
                    >
                      <Text style={[typography.bodyStrong, styles.link]}>
                        가입하기
                      </Text>
                    </Pressable>
                  </View>
                )}
              </View>
            )}

            {showForm && (
              <View style={styles.privacyNote}>
                <LockIcon width={14} height={14} />
                <Text style={[typography.caption, styles.tertiary]}>
                  이름·연락처 대응표는 이 기기에 저장돼요
                </Text>
              </View>
            )}
          </View>

          {onEnterDemo && (
            <View style={styles.footer}>
              <Button
                fullWidth
                variant="secondary"
                label="시연 화면 열기"
                disabled={submitting}
                onPress={onEnterDemo}
              />
            </View>
          )}
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: colors.bgCanvas,
  },
  flex: {
    flex: 1,
  },
  scroll: {
    flexGrow: 1,
    justifyContent: 'space-between',
  },
  body: {
    paddingTop: 48,
    paddingHorizontal: 24,
    paddingBottom: 24,
    gap: 16,
    alignItems: 'flex-start',
  },
  title: {
    color: colors.textPrimary,
  },
  description: {
    color: colors.textSecondary,
  },
  tertiary: {
    color: colors.textTertiary,
  },
  link: {
    color: colors.brandPrimary,
  },
  form: {
    marginTop: 8,
    alignSelf: 'stretch',
    paddingTop: 8,
    gap: 12,
  },
  signUp: {
    flexDirection: 'row',
    justifyContent: 'center',
    alignItems: 'center',
    gap: 4,
  },
  privacyNote: {
    marginTop: 12,
    alignSelf: 'stretch',
    flexDirection: 'row',
    justifyContent: 'center',
    alignItems: 'center',
    gap: 6,
  },
  footer: {
    paddingHorizontal: 24,
    paddingBottom: 32,
  },
  error: {
    color: colors.statusDanger,
  },
});
