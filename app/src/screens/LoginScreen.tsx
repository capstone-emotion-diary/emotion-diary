import { useState } from 'react';
import {
  Alert,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import BookIcon from '../assets/icons/book-28.svg';
import LockIcon from '../assets/icons/lock-14-tertiary.svg';
import { Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { IconCircle } from '../components/IconCircle';
import { TextField } from '../components/TextField';
import { colors, radius, typography } from '../theme/tokens';

type LoginScreenProps = {
  // 로그인 성공 또는 개발용 건너뛰기 → 10 대화 목록
  onLoggedIn: () => void;
};

// 00 로그인: 이메일·비밀번호 로그인.
// 백엔드 로그인 API 가 아직 없어서, 지금은 두 칸이 모두 채워지면 통과시킨다.
export function LoginScreen({ onLoggedIn }: LoginScreenProps) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const canSubmit = email.trim().length > 0 && password.length > 0;

  return (
    <SafeAreaView style={styles.screen} edges={['top', 'bottom']}>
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
            <Text style={[typography.titleLarge, styles.title]}>
              다시 만나서 반가워요
            </Text>
            <Text style={[typography.bodyLarge, styles.description]}>
              로그인하고 오늘 이야기를 이어가세요.
            </Text>

            <View style={styles.form}>
              <TextField
                label="이메일"
                placeholder="name@example.com"
                value={email}
                onChangeText={setEmail}
                keyboardType="email-address"
                autoCapitalize="none"
                autoComplete="email"
                textContentType="emailAddress"
              />
              <TextField
                label="비밀번호"
                placeholder="비밀번호 입력"
                value={password}
                onChangeText={setPassword}
                secureTextEntry
                autoCapitalize="none"
                autoComplete="password"
                textContentType="password"
              />
              <Button
                fullWidth
                label="로그인"
                disabled={!canSubmit}
                onPress={onLoggedIn}
              />
              <View style={styles.signUp}>
                <Text style={[typography.bodyMedium, styles.description]}>
                  계정이 없나요?
                </Text>
                <Text
                  accessibilityRole="button"
                  style={[typography.bodyStrong, styles.link]}
                  onPress={() =>
                    Alert.alert('준비 중', '회원가입은 준비 중이에요.')
                  }
                >
                  가입하기
                </Text>
              </View>
            </View>

            <View style={styles.privacyNote}>
              <LockIcon width={14} height={14} />
              <Text style={[typography.caption, styles.tertiary]}>
                로그인해도 이름·연락처 대응표는 이 폰에만 남아요
              </Text>
            </View>
          </View>

          {__DEV__ && (
            <View style={styles.footer}>
              {/* 개발 빌드 전용. 출시 빌드(__DEV__ = false)에서는 렌더하지 않는다. */}
              <View style={styles.devBox}>
                <View style={styles.devHead}>
                  <Badge label="개발용" tone="warning" />
                  <Text style={[typography.bodyStrong, styles.title]}>
                    개발 빌드에서만 보여요
                  </Text>
                </View>
                <Text style={[typography.caption, styles.description]}>
                  테스트 계정 없이 바로 대화 목록으로 들어가요. 출시 버전에는 이
                  상자가 없어요.
                </Text>
                <Button
                  fullWidth
                  variant="secondary"
                  label="로그인 건너뛰기"
                  onPress={onLoggedIn}
                />
              </View>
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
  devBox: {
    padding: 14,
    gap: 10,
    borderRadius: radius.r12,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.statusWarning,
    backgroundColor: colors.statusWarningContainer,
  },
  devHead: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
});
