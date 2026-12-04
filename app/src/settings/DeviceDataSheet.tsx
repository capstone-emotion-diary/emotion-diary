import { useState } from 'react';
import { DeviceEventEmitter, Platform, Text } from 'react-native';
import { BottomSheet } from '../components/BottomSheet';
import { Button } from '../components/Button';
import { TextField } from '../components/TextField';
import { useAuth } from '../auth/AuthContext';
import { typography } from '../theme/tokens';
import { deviceBackup, eraseDeviceIdentity } from './deviceBackup';

export type DeviceDataPage = 'flow' | 'recovery' | 'erase';
export function DeviceDataSheet({
  page,
  onClose,
}: {
  page: DeviceDataPage;
  onClose: () => void;
}) {
  const { session } = useAuth();
  const [mode, setMode] = useState<'import' | 'export'>();
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const available = Platform.OS === 'android' && session?.kind === 'account';
  async function submit() {
    if (!available || busy) return;
    setBusy(true);
    setNotice('');
    try {
      if (page === 'erase') {
        await eraseDeviceIdentity(session.user.id);
        onClose();
        DeviceEventEmitter.emit('identityDirectoryErased', session.user.id);
      } else if (mode) {
        const done = await deviceBackup(
          {
            authority: session.serviceServer,
            server: session.server,
            account: session.user.id,
          },
          mode,
          password,
        );
        setNotice(
          !done
            ? '파일 선택을 취소했어요.'
            : mode === 'export'
              ? '선택한 위치에 암호화 백업을 저장했어요.'
              : '대응표를 가져왔어요. 일기 탭에서 기록을 열어 보세요.',
        );
        if (done) {
          setMode(undefined);
          setPassword('');
          setConfirm('');
        }
      }
    } catch (cause) {
      setNotice(
        cause instanceof Error && cause.message === 'empty_backup'
          ? '이 계정에서 백업할 이름이 아직 없어요.'
          : page === 'erase'
            ? '대응표를 지우지 못했어요.'
            : '백업을 처리하지 못했어요. 같은 계정과 서버인지, 파일과 암호가 맞는지 확인해 주세요.',
      );
    } finally {
      setBusy(false);
    }
  }
  function select(next: 'import' | 'export') {
    setMode(next);
    setPassword('');
    setConfirm('');
    setNotice('');
  }
  return (
    <BottomSheet
      visible
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <Text accessibilityRole="header" style={typography.titleMedium}>
        {page === 'flow'
          ? '내 이야기는 어디까지 나가나요?'
          : page === 'erase'
            ? '이 계정의 기기 기록을 지울까요?'
            : '기기 변경과 대응표 복구'}
      </Text>
      {page === 'flow' ? (
        <>
          <Text style={typography.bodyMedium}>
            작성한 원문, 이름과 가림 표시의 대응표, 전송 대기 발언은 이 기기에
            저장돼요. 서버와 AI에는 가린 문장과 가림 표시가 전달돼요. 자동
            탐지가 놓친 정보는 보낼 문장을 확인할 때 직접 가릴 수 있어요.
          </Text>
          <Text style={typography.bodyMedium}>
            서버는 계정별 마스킹 대화와 확정한 일기를 보관해요. 기억 검색이 켜져
            있으면 이전 대화와 일기의 관련 구절도 답변 생성에 사용해요.
          </Text>
        </>
      ) : page === 'erase' && available ? (
        <>
          <Text style={typography.bodyMedium}>
            이 Android 기기에 저장된 이름·대응표, 이전 대화를 여는 정보와 미전송
            발언, 가져온 대응표를 함께 지워요. 이 작업은 되돌릴 수 없어요.
            필요하면 먼저 암호화 백업을 만드세요.
          </Text>
          <Text style={typography.bodyMedium}>
            서버에 확정한 일기와 다른 계정, 이미 내보낸 파일은 각각 보관돼요. 이
            기기에서는 새 대화부터 다시 시작해요.
          </Text>
          <Button
            fullWidth
            variant="secondary"
            disabled={busy}
            label="취소"
            onPress={onClose}
          />
          <Button
            fullWidth
            disabled={busy}
            label="이 계정의 기기 기록 지우기"
            onPress={() => void submit()}
          />
        </>
      ) : (
        <>
          <Text style={typography.bodyMedium}>
            같은 기기에서 앱을 다시 열면 그 계정의 이름과 대기 발언을 이어갈 수
            있어요. 계정을 바꾸면 해당 계정의 기록만 보여요.
          </Text>
          <Text style={typography.bodyMedium}>
            새 기기나 재설치 후에는 서버의 일기를 가린 상태로 읽어요. 이전
            기기에서 만든 대응표 백업을 가져오면 일치하는 일기에서 이름을 읽을
            수 있어요. 기존 대화 이어쓰기와 미전송 발언은 이전 기기에만 남아요.
          </Text>
          {available ? (
            <>
              <Text style={typography.bodyMedium}>
                대응표 파일은 이 기기에서 암호화해 선택한 위치에 저장해요. 같은
                계정·서버와 백업 암호가 필요해요. 잃어버린 암호는 복구할 수
                없고, 파일을 폐기하려면 저장한 위치에서 모든 복사본을 지워
                주세요.
              </Text>
              <Button
                fullWidth
                variant="secondary"
                disabled={busy}
                label="암호화 백업 만들기"
                onPress={() => select('export')}
              />
              <Button
                fullWidth
                variant="secondary"
                disabled={busy}
                label="백업 가져오기"
                onPress={() => select('import')}
              />
              {mode && (
                <>
                  <TextField
                    label={
                      mode === 'export'
                        ? '새 백업 암호 (12자 이상)'
                        : '백업 암호'
                    }
                    secureTextEntry
                    autoCapitalize="none"
                    maxLength={256}
                    value={password}
                    onChangeText={setPassword}
                  />
                  {mode === 'export' && (
                    <TextField
                      label="백업 암호 확인"
                      secureTextEntry
                      autoCapitalize="none"
                      maxLength={256}
                      value={confirm}
                      onChangeText={setConfirm}
                    />
                  )}
                  <Button
                    fullWidth
                    label={
                      busy
                        ? '처리 중…'
                        : mode === 'export'
                          ? '저장할 위치 선택'
                          : '백업 파일 선택'
                    }
                    disabled={
                      busy ||
                      password.length < 12 ||
                      (mode === 'export' && password !== confirm)
                    }
                    onPress={() => void submit()}
                  />
                </>
              )}
            </>
          ) : (
            <Text style={typography.bodyMedium}>
              대응표의 저장·복구·삭제는 로그인한 Android 기기의 설정에서 할 수
              있어요.
            </Text>
          )}
        </>
      )}
      {!!notice && (
        <Text accessibilityRole="alert" style={typography.bodyMedium}>
          {notice}
        </Text>
      )}
    </BottomSheet>
  );
}
