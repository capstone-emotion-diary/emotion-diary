import { useAuth } from '../auth/AuthContext';
import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import { useFocusEffect } from '@react-navigation/native';
import {
  Keyboard,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';

import type {
  BackgroundConversation,
  Confirmation,
  Prepared,
} from '../../modules/local-identity';
import {
  policyKey,
  reviewSensitive,
  type SensitiveSettings,
} from '../settings/sensitivePolicy';
import { useSettings } from '../settings/SettingsContext';
import {
  prepareSendReview,
  reviewFromSpans,
  type SendReview,
} from '../conversation/prepareSendReview';
import type {
  PreparedSend,
  SentContent,
  WhoCheck,
  WhoChoice,
} from '../conversation/sendCheck';
import {
  applyReview,
  finalizeReview,
  pendingIdentity,
  type ReviewedTurn,
} from '../conversation/reviewedTurn';
import { newRequestId } from '../conversation/runtime';
import { MessageReview } from './MessageReview';
import { WhoCheckSheet } from './WhoCheckSheet';
import SendIcon from '../assets/icons/send.svg';
import { colors, radius, typography } from '../theme/tokens';

const configuredLimit = Number(
  process.env.EXPO_PUBLIC_CONVERSATION_MAX_MESSAGE_CHARS ?? 2000,
);
const wireLimit =
  Number.isSafeInteger(configuredLimit) &&
  configuredLimit > 0 &&
  configuredLimit <= 20000
    ? configuredLimit
    : 2000;
export type ComposerProps = {
  placeholder?: string;
  initialText?: string;
  disabled?: boolean;
} & (
  | {
      sessionId: string;
      onSend: (turn: PreparedSend) => Promise<void>;
      onPreviewSend?: never;
    }
  | {
      sessionId?: never;
      onSend?: never;
      onPreviewSend: (content: SentContent) => void;
    }
);

type Draft = SendReview & {
  policy?: SensitiveSettings;
  local?: { client: BackgroundConversation; prepared: Prepared };
};
type IdentityReview = {
  turn: ReviewedTurn;
  confirmations: Confirmation[];
  who: WhoCheck;
};

// Figma Composer 컴포넌트: 입력칸 + 보내기 버튼.
export function Composer(props: ComposerProps) {
  const { placeholder = '오늘 있었던 일을 들려주세요', disabled } = props;
  const [text, setText] = useState(props.initialText ?? '');
  const length = Array.from(text).length;
  const { openConversation } = useAuth();
  const { reviewMode, sensitive, sensitiveReady } = useSettings();
  const latestPolicy = useRef(sensitive);
  useLayoutEffect(() => {
    latestPolicy.current = sensitive;
  }, [sensitive]);
  function checkPolicy(draft: Draft) {
    if (
      draft.policy &&
      policyKey(draft.policy) !== policyKey(latestPolicy.current)
    )
      throw new Error('privacy_settings_changed');
  }
  const [review, setReview] = useState<Draft>();
  const [identity, setIdentity] = useState<IdentityReview>();
  const [choice, setChoice] = useState<WhoChoice>();
  const [error, setError] = useState('');
  const [preparing, setPreparing] = useState(false);
  const pending = useRef<object | null>(null);
  useFocusEffect(
    useCallback(
      () => () => {
        pending.current = null;
        setPreparing(false);
        setReview(undefined);
        setIdentity(undefined);
        setChoice(undefined);
        setError('');
      },
      [],
    ),
  );
  const canSend =
    !disabled &&
    reviewMode !== null &&
    sensitiveReady &&
    !preparing &&
    !review &&
    text.trim().length > 0 &&
    length <= 2200;

  function closeReview() {
    setReview(undefined);
    setIdentity(undefined);
    setChoice(undefined);
  }
  function cancelReview() {
    pending.current = null;
    setPreparing(false);
    closeReview();
  }
  async function run(operation: (active: () => boolean) => Promise<void>) {
    if (pending.current || disabled) return;
    const request = {};
    pending.current = request;
    setPreparing(true);
    setError('');
    const active = () => pending.current === request;
    try {
      await operation(active);
    } catch (failure) {
      if (active()) {
        closeReview();
        setError(
          failure instanceof Error &&
            failure.message === 'privacy_settings_changed'
            ? '민감정보 설정이 바뀌었어요. 입력한 내용을 다시 확인해 주세요.'
            : failure instanceof Error &&
                [
                  'required_mask_released',
                  'contact_span_conflict',
                  'unmasked_contact',
                ].includes(failure.message)
              ? '연락처와 필수 가림 표시는 유지해 주세요. 아직 보내지 않았어요.'
              : failure instanceof Error &&
                  failure.message === 'conversation_message_too_long'
                ? `가린 문장이 ${wireLimit}자를 넘었어요. 원문을 나누어 보내 주세요.`
                : '기기에서 가림 처리를 마치지 못했어요. 입력한 내용을 확인하고 다시 시도해 주세요.',
        );
      }
    } finally {
      if (active()) {
        pending.current = null;
        setPreparing(false);
      }
    }
  }

  async function finish(
    draft: Draft,
    turn: ReviewedTurn,
    confirmations: Confirmation[],
    active: () => boolean,
  ) {
    if (!active() || !draft.local || !props.onSend) return;
    checkPolicy(draft);
    const who = pendingIdentity(turn, confirmations);
    if (who) {
      setReview(draft);
      setIdentity({ turn, confirmations, who });
      setChoice(undefined);
      return;
    }
    const message = await finalizeReview(
      draft.local.client,
      turn,
      confirmations,
    );
    if (!active()) return;
    checkPolicy(draft);
    const masked = message.sentContent.parts
      .map((p) => (p.kind === 'text' ? p.text : p.sent))
      .join('');
    if (Array.from(masked).length > wireLimit)
      throw Error('conversation_message_too_long');
    closeReview();
    setText('');
    await props.onSend(message);
  }
  async function confirm(
    draft: Draft,
    content: SentContent,
    active: () => boolean,
  ) {
    checkPolicy(draft);
    const checked = reviewSensitive(content, latestPolicy.current);
    if (checked.found) {
      setIdentity(undefined);
      setReview({ ...draft, content: checked.content });
      return;
    }
    content = checked.content;
    if (props.onPreviewSend) {
      props.onPreviewSend(content);
      closeReview();
      setText('');
    } else if (draft.local) {
      const turn = await applyReview(
        draft.local.client,
        draft.local.prepared,
        content,
        newRequestId,
      );
      await finish(draft, turn, [], active);
    }
  }
  function submit() {
    if (!canSend) return;
    Keyboard.dismiss();
    void run(async (active) => {
      let draft: Draft;
      if (props.onPreviewSend) {
        draft = await prepareSendReview(text);
      } else {
        const client = await openConversation();
        if (!active()) return;
        const prepared = await client.prepare(
          props.sessionId,
          newRequestId(),
          text,
        );
        draft = {
          ...reviewFromSpans(text, prepared.spans),
          local: { prepared, client },
        };
      }
      if (!active()) return;
      const protectedDraft = reviewSensitive(draft.content, sensitive);
      draft = { ...draft, content: protectedDraft.content, policy: sensitive };
      const unresolved = draft.local
        ? draft.local.prepared.plans.some(
            (plan) => plan.action === 'unresolved',
          )
        : draft.needsReview;
      if (reviewMode === 'always' || unresolved || protectedDraft.found)
        setReview(draft);
      else await confirm(draft, draft.content, active);
    });
  }
  function confirmIdentity() {
    if (!identity || !choice || !review) return;
    const { turn, who, confirmations } = identity;
    void run(async (active) => {
      if (choice.kind === 'not_name') {
        const content = {
          parts: turn.content.parts.map((p) =>
            p.kind === 'mask' && p.id === who.partId
              ? { kind: 'text' as const, text: p.original }
              : p,
          ),
          items: turn.content.items.filter((item) => item.id !== who.partId),
        };
        await confirm(review, content, active);
        return;
      }
      const mentionId =
        turn.prepared.spans[turn.partIds.indexOf(who.partId)].mentionId;
      const confirmation: Confirmation =
        choice.kind === 'new'
          ? { mentionId, action: 'new' }
          : { mentionId, action: 'existing', entityId: choice.entityId };
      await finish(review, turn, [...confirmations, confirmation], active);
    });
  }
  return (
    <>
      {!!error && (
        <Text accessibilityRole="alert" style={styles.error}>
          {error}
        </Text>
      )}
      {length > 0 && (
        <Text
          accessibilityLiveRegion="polite"
          style={[typography.caption, styles.counter]}
        >
          {length} / 2200자{length > 2200 ? ' · 나누어 보내 주세요' : ''}
        </Text>
      )}
      <View style={styles.bar}>
        <TextInput
          accessibilityLabel="메시지 입력"
          placeholder={placeholder}
          placeholderTextColor={colors.textTertiary}
          value={text}
          onChangeText={setText}
          editable={!preparing && !disabled}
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
      {review && !identity && (
        <MessageReview
          key={review.content.parts
            .map((part) => (part.kind === 'mask' ? part.id : ''))
            .join('/')}
          initialParts={review.content.parts}
          initialItems={review.content.items}
          sensitiveSettings={review.policy}
          detectionFailed={review.detectionFailed}
          onCancel={cancelReview}
          onConfirm={(content) =>
            void run((active) => confirm(review, content, active))
          }
        />
      )}
      {identity && (
        <WhoCheckSheet
          visible
          who={identity.who}
          choice={choice}
          onChoice={setChoice}
          onCancel={cancelReview}
          onConfirm={confirmIdentity}
        />
      )}
    </>
  );
}

const styles = StyleSheet.create({
  counter: {
    textAlign: 'right',
    paddingHorizontal: 16,
    color: colors.textSecondary,
  },
  error: {
    ...typography.caption,
    color: colors.textPrimary,
    paddingHorizontal: 12,
    paddingTop: 4,
  },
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
