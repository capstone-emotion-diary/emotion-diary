import { useState } from 'react';
import { Platform, Text, View } from 'react-native';
import type { LocalConversation } from '../conversation/local';
import { readServerHistory } from '../conversation/serverHistory';
import { Button } from './Button';

export function ServerHistoryPicker({
  onOpen,
}: {
  onOpen: (conversation: LocalConversation) => void;
}) {
  const [error, setError] = useState('');
  if (
    Platform.OS !== 'web' ||
    typeof window === 'undefined' ||
    new URLSearchParams(window.location.search).get('demo') !== '1'
  )
    return null;

  function choose() {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.json,application/json';
    input.onchange = async () => {
      const file = input.files?.[0];
      if (!file) return;
      try {
        if (file.size > 8 * 1024 * 1024) throw Error('too_large');
        const history = readServerHistory(JSON.parse(await file.text()));
        setError('');
        onOpen(history);
      } catch {
        setError(
          '완료된 턴이 담긴 chat show JSON 파일을 선택해 주세요 (최대 8MB).',
        );
      }
    };
    input.click();
  }
  return (
    <View>
      <Button
        fullWidth
        variant="secondary"
        label="PC 대화 이력 열기"
        onPress={choose}
      />
      {error && <Text accessibilityRole="alert">{error}</Text>}
    </View>
  );
}
