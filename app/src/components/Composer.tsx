import { useCallback, useRef, useState } from 'react';
import { useFocusEffect } from '@react-navigation/native';
import {
  Keyboard,
  Platform,
  Pressable,
  StyleSheet,
  TextInput,
  View,
} from 'react-native';

import { localIdentity } from '../../modules/local-identity';
import { useSettings } from '../settings/SettingsContext';
import {
  prepareSendReview,
  type SendReview,
} from '../conversation/prepareSendReview';
import type { SentContent } from '../conversation/sendCheck';
import { MessageReview } from './MessageReview';
import SendIcon from '../assets/icons/send.svg';
import { colors, radius, typography } from '../theme/tokens';

type ComposerProps = {
  placeholder?: string;
} & (
  | {
      onSend: (content: SentContent) => void;
      onSendText?: never;
      initialDraft?: never;
      draftLocked?: never;
    }
  | {
      onSend?: never;
      onSendText: (text: string) => Promise<boolean>;
      initialDraft?: string;
      draftLocked?: boolean;
    }
);

// Figma Composer 컴포넌트: 입력칸 + 보내기 버튼.
export function Composer({
  onSend,
  onSendText,
  initialDraft,
  draftLocked = false,
  placeholder = '오늘 있었던 일을 들려주세요',
}: ComposerProps) {
  const [text, setText] = useState('');
  const draft = draftLocked ? (initialDraft ?? '') : text;
  const { reviewMode } = useSettings();
  const [review, setReview] = useState<SendReview>();
  const [preparing, setPreparing] = useState(false);
  const pending = useRef<object | null>(null);
  const nativeSend = !!onSendText;
  useFocusEffect(
    useCallback(
      () => () => {
        if (!nativeSend) {
          pending.current = null;
          setPreparing(false);
        }
        setReview(undefined);
      },
      [nativeSend],
    ),
  );
  const canSend =
    reviewMode !== null && !preparing && !review && draft.trim().length > 0;
  const send = (content: SentContent) => {
    onSend?.(content);
    setReview(undefined);
    setText('');
  };
  async function submit() {
    if (!canSend || pending.current) return;
    const request = {};
    pending.current = request;
    setPreparing(true);
    Keyboard.dismiss();
    try {
      if (onSendText) {
        const complete = await onSendText(draft);
        setText(complete ? '' : draft);
        return;
      }
      const result = await prepareSendReview(
        text,
        Platform.OS === 'android' ? localIdentity.detectEntities : undefined,
      );
      if (pending.current !== request) return;
      if (reviewMode === 'always' || result.needsReview) setReview(result);
      else send(result.content);
    } finally {
      if (pending.current === request) {
        pending.current = null;
        setPreparing(false);
      }
    }
  }

  return (
    <>
      <View style={styles.bar}>
        <TextInput
          accessibilityLabel="메시지 입력"
          placeholder={placeholder}
          placeholderTextColor={colors.textTertiary}
          value={draft}
          onChangeText={setText}
          editable={!preparing && !draftLocked}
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
          onPress={() => void submit()}
          style={[styles.send, !canSend && styles.sendDisabled]}
        >
          <SendIcon width={22} height={22} color={colors.textOnPrimary} />
        </Pressable>
      </View>
      {review && (
        <MessageReview
          initialParts={review.content.parts}
          initialItems={review.content.items}
          detectionFailed={review.detectionFailed}
          onCancel={() => setReview(undefined)}
          onConfirm={send}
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
