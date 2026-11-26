import { useState } from 'react';
import {
  Keyboard,
  Platform,
  Pressable,
  StyleSheet,
  TextInput,
  View,
} from 'react-native';

import type { SentContent } from '../conversation/sendCheck';
import { MessageReview } from './MessageReview';
import SendIcon from '../assets/icons/send.svg';
import { colors, radius, typography } from '../theme/tokens';

type ComposerProps = {
  onSend: (content: SentContent) => void;
  placeholder?: string;
};

// Figma Composer 컴포넌트: 입력칸 + 보내기 버튼.
export function Composer({
  onSend,
  placeholder = '오늘 있었던 일을 들려주세요',
}: ComposerProps) {
  const [text, setText] = useState('');
  const [reviewing, setReviewing] = useState(false);
  const canSend = text.trim().length > 0;

  return (
    <>
      <View style={styles.bar}>
        <TextInput
          accessibilityLabel="메시지 입력"
          placeholder={placeholder}
          placeholderTextColor={colors.textTertiary}
          value={text}
          onChangeText={setText}
          multiline
          // 웹은 여러 줄 입력칸을 기본 2줄로 그려서 1줄에서 시작하게 한다.
          numberOfLines={Platform.OS === 'web' ? 1 : undefined}
          style={styles.input}
        />
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="보내기"
          accessibilityState={{ disabled: !canSend }}
          disabled={!canSend}
          onPress={() => {
            Keyboard.dismiss();
            setReviewing(true);
          }}
          style={[styles.send, !canSend && styles.sendDisabled]}
        >
          <SendIcon width={22} height={22} color={colors.textOnPrimary} />
        </Pressable>
      </View>
      {reviewing && (
        <MessageReview
          initialParts={[{ kind: 'text', text }]}
          onCancel={() => setReviewing(false)}
          onConfirm={(reviewed) => {
            onSend(reviewed);
            setReviewing(false);
            setText('');
          }}
        />
      )}
    </>
  );
}

const styles = StyleSheet.create({
  bar: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: 8,
    paddingHorizontal: 12,
    paddingVertical: 12,
    borderTopWidth: 1,
    borderTopColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  input: {
    ...typography.bodyMedium,
    // TextInput 은 lineHeight 를 주면 플랫폼마다 세로 정렬이 어긋나서 뺀다.
    lineHeight: undefined,
    flex: 1,
    minHeight: 44,
    maxHeight: 120,
    paddingHorizontal: 16,
    paddingTop: 12,
    paddingBottom: 12,
    borderRadius: 22,
    backgroundColor: colors.bgSubtle,
    color: colors.textPrimary,
  },
  send: {
    width: 44,
    height: 44,
    borderRadius: radius.full,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.brandPrimary,
  },
  sendDisabled: {
    opacity: 0.5,
  },
});
