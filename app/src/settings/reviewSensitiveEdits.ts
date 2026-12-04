import { Alert, Platform } from 'react-native';
import { useCallback, useLayoutEffect, useRef } from 'react';
import { useSettings } from './SettingsContext';
import {
  approvedEditValues,
  type SensitiveEditAttempt,
} from './sensitiveEditAttempt';
import type { SensitiveSettings } from './sensitivePolicy';
export type { SensitiveEditAttempt } from './sensitiveEditAttempt';

function confirmEdits(message: string): Promise<boolean> {
  if (Platform.OS === 'web') return Promise.resolve(window.confirm(message));
  return new Promise((resolve) =>
    Alert.alert(
      '보낼 민감표현 확인',
      message,
      [
        { text: '취소', style: 'cancel', onPress: () => resolve(false) },
        { text: '이대로 보내기', onPress: () => resolve(true) },
      ],
      { cancelable: true, onDismiss: () => resolve(false) },
    ),
  );
}

export function useReviewSensitiveEdits() {
  const { sensitiveReady, sensitive } = useSettings();
  const current = useRef<SensitiveSettings | undefined>(undefined);
  useLayoutEffect(() => {
    current.current = sensitiveReady ? sensitive : undefined;
    return () => {
      current.current = undefined;
    };
  }, [sensitive, sensitiveReady]);
  return useCallback(
    (attempt: SensitiveEditAttempt, values: string[]) =>
      approvedEditValues(attempt, values, () => current.current, confirmEdits),
    [],
  );
}
