import { createElement, useRef, useState, type ChangeEvent } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { Button } from '../components/Button';
import { colors, typography } from '../theme/tokens';
import { useDiaryArchive } from './DiaryArchive';

export function BrowserDiaryIdentityPanel() {
  const { browserIdentity } = useDiaryArchive();
  const input = useRef<HTMLInputElement>(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  if (!browserIdentity) return null;

  async function importFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = '';
    if (!browserIdentity || !file) return;
    setError('');
    setNotice('');
    try {
      await browserIdentity.importFile(file);
      setNotice('이 브라우저에 이름 대응표를 저장했어요.');
    } catch (cause) {
      const code = cause instanceof Error ? cause.message : '';
      setError(
        code === 'browser_identity_scope_mismatch'
          ? '이 계정과 일기 서버에 맞는 대응표 파일을 선택해 주세요.'
          : code === 'browser_identity_storage_error' ||
              code === 'browser_identity_unavailable'
            ? '브라우저에 저장하지 못했어요. 사이트 저장소 설정을 확인해 주세요.'
            : '이름 대응표 파일을 읽을 수 없어요. 원래 기기에서 받은 JSON 파일을 선택해 주세요.',
      );
    }
  }

  async function forget() {
    if (!browserIdentity) return;
    setError('');
    setNotice('');
    try {
      await browserIdentity.forget();
      setNotice('이 브라우저에서 이름 대응표를 지웠어요.');
    } catch {
      setError('대응표를 지우지 못했어요. 잠시 후 다시 시도해 주세요.');
    }
  }

  return (
    <View style={styles.panel}>
      <Text
        accessibilityRole="header"
        style={[typography.titleMedium, styles.primary]}
      >
        이 브라우저에서 이름 보기
      </Text>
      <Text style={[typography.bodyMedium, styles.secondary]}>
        원래 기기에서 만든 이름 대응표를 가져오면 이 브라우저에서 일기를 읽을 때
        가려진 이름을 볼 수 있어요. 파일은 서버로 보내지 않으며 이 브라우저의
        사이트 저장소에 암호화해 보관해요. 내 브라우저에서만 사용하세요.
      </Text>
      {browserIdentity.available ? (
        <>
          {createElement('input', {
            ref: input,
            type: 'file',
            accept: '.json,application/json',
            'aria-label': '대응표 파일',
            hidden: true,
            disabled: browserIdentity.busy,
            onChange: (event: ChangeEvent<HTMLInputElement>) =>
              void importFile(event),
          })}
          <Button
            fullWidth
            variant="secondary"
            label="대응표 파일 가져오기"
            disabled={browserIdentity.busy}
            onPress={() => input.current?.click()}
          />
          {browserIdentity.hasMappings && (
            <Button
              fullWidth
              variant="ghost"
              label="이 브라우저에서 대응표 지우기"
              disabled={browserIdentity.busy}
              onPress={() => void forget()}
            />
          )}
        </>
      ) : (
        <Text style={[typography.caption, styles.secondary]}>
          이 브라우저에서 안전한 사이트 저장소를 사용할 수 없어요.
        </Text>
      )}
      {!!notice && (
        <Text
          accessibilityLiveRegion="polite"
          style={[typography.caption, styles.secondary]}
        >
          {notice}
        </Text>
      )}
      {!!error && (
        <Text
          accessibilityRole="alert"
          style={[typography.caption, styles.error]}
        >
          {error}
        </Text>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  panel: { gap: 10 },
  primary: { color: colors.textPrimary },
  secondary: { color: colors.textSecondary },
  error: { color: colors.statusDanger },
});
