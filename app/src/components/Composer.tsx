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
import { useRequiredModel } from '../settings/ModelDownloadsContext';
import { ModelNotice } from '../settings/ModelNotice';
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
  blockingIdentity,
  pendingIdentity,
  type ReviewedTurn,
} from '../conversation/reviewedTurn';
import { newRequestId } from '../conversation/runtime';
import { Button } from './Button';
import { BottomSheet } from './BottomSheet';
import { sentText } from '../conversation/generalizeReview';
import { MessageReview } from './MessageReview';
import { WhoCheckSheet } from './WhoCheckSheet';
import SendIcon from '../assets/icons/send.svg';
import { colors, radius, typography } from '../theme/tokens';

import {
  assertMaskedLength,
  conversationInputError,
  CONVERSATION_ORIGINAL_LIMIT,
  DEFAULT_MASKED_LIMIT,
} from '../../modules/local-identity/conversationLimits';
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
  generalize?: boolean;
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
  const { reviewMode, sensitive, sensitiveReady, generalization } =
    useSettings();
  const generalizationEnabled =
    Platform.OS === 'android' ? generalization : false;
  const required = useRequiredModel(
    'identity',
    ...(generalizationEnabled ? ['generalization' as const] : []),
  );
  const missing = props.onSend ? required : undefined;
  const latestMode = useRef(generalizationEnabled);
  const ready = useRef(sensitiveReady);
  const latestPolicy = useRef(sensitive);
  useLayoutEffect(() => {
    latestPolicy.current = sensitive;
    latestMode.current = generalizationEnabled;
    ready.current = sensitiveReady;
  }, [sensitive, sensitiveReady, generalizationEnabled]);
  function checkPolicy(draft: Draft) {
    if (
      !ready.current ||
      draft.generalize !== latestMode.current ||
      (draft.policy &&
        policyKey(draft.policy) !== policyKey(latestPolicy.current))
    )
      throw new Error('privacy_settings_changed');
  }
  const [finalReview, setFinalReview] = useState<{
    draft: Draft;
    message: PreparedSend;
  }>();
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
        setFinalReview(undefined);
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
    !missing &&
    reviewMode !== null &&
    sensitiveReady &&
    !preparing &&
    generalizationEnabled !== null &&
    !finalReview &&
    !review &&
    text.trim().length > 0 &&
    length <= CONVERSATION_ORIGINAL_LIMIT;

  function closeReview() {
    setFinalReview(undefined);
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
        setError(conversationInputError(failure));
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
    closeReview();
    const message = await finalizeReview(
      draft.local.client,
      turn,
      confirmations,
      true,
      draft.generalize
        ? draft.local.client.generalizeTurn.bind(draft.local.client)
        : undefined,
    );
    if (!active()) return;
    checkPolicy(draft);
    const masked = sentText(message.sentContent.parts);
    assertMaskedLength(masked, await draft.local.client.maskedMessageLimit());
    if (!active()) return;
    checkPolicy(draft);
    closeReview();
    setFinalReview({ draft, message });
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
      assertMaskedLength(
        content.parts
          .map((p) => (p.kind === 'text' ? p.text : p.sent))
          .join(''),
        DEFAULT_MASKED_LIMIT,
      );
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
        const prepared = await client.prepareTurn(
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
      draft = {
        ...draft,
        content: protectedDraft.content,
        policy: sensitive,
        generalize: generalizationEnabled === true,
      };
      const unresolved = draft.local
        ? Boolean(blockingIdentity(draft.local.prepared))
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
      {missing && <ModelNotice group={missing} />}
      {!!error && (
        <Text accessibilityRole="alert" style={styles.error}>
          {error}
        </Text>
      )}
      {preparing && !review && !identity && !finalReview && (
        <Text accessibilityLiveRegion="polite" style={styles.counter}>
          기기에서 전송문을 준비하고 있어요…
        </Text>
      )}
      {length > 0 && (
        <Text
          accessibilityLiveRegion="polite"
          style={[typography.caption, styles.counter]}
        >
          {length} / {CONVERSATION_ORIGINAL_LIMIT}자
          {length > CONVERSATION_ORIGINAL_LIMIT ? ' · 나누어 보내 주세요' : ''}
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
          <SendIcon
            width={22}
            height={22}
            color={canSend ? colors.textOnPrimary : colors.textSecondary}
          />
        </Pressable>
      </View>
      {review && !identity && (
        <MessageReview
          key={review.content.parts
            .map((part) => (part.kind === 'mask' ? part.id : ''))
            .join('/')}
          confirmLabel={props.onSend ? '전송문 확인' : undefined}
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
      {finalReview && (
        <BottomSheet visible onClose={cancelReview}>
          <Text accessibilityRole="header" style={typography.titleMedium}>
            최종 전송문
          </Text>
          <Text selectable style={typography.bodyMedium}>
            {sentText(finalReview.message.sentContent.parts)}
          </Text>
          <Button
            label="이대로 보내기"
            disabled={preparing || disabled}
            onPress={() =>
              void run(async () => {
                checkPolicy(finalReview.draft);
                closeReview();
                setText('');
                await props.onSend?.(finalReview.message);
              })
            }
          />
          <Button
            variant="secondary"
            label="다시 작성하기"
            onPress={cancelReview}
          />
        </BottomSheet>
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
    paddingVertical: 8,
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
    backgroundColor: colors.brandPrimaryContainer,
  },
});
