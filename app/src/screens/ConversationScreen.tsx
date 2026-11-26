import { useEffect, useRef, useState } from 'react';
import {
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import AlertIcon from '../assets/icons/alert.svg';
import CheckIcon from '../assets/icons/check.svg';
import HistoryIcon from '../assets/icons/history.svg';
import LockIcon from '../assets/icons/lock.svg';
import RefreshIcon from '../assets/icons/refresh.svg';
import { Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { SentContentSheet } from '../components/SentContentSheet';
import { BottomSheet } from '../components/BottomSheet';
import { ChatBubble } from '../components/ChatBubble';
import { Composer } from '../components/Composer';
import { SafetyCard } from '../components/SafetyCard';
import { TopBar } from '../components/TopBar';
import {
  formatDay,
  type LocalConversation,
  type LocalMessage,
} from '../conversation/local';
import type { SentContent } from '../conversation/sendCheck';
import { errorView } from '../conversation/errors';
import {
  revealedReplyEnd,
  type ReplyRevealPlan,
} from '../conversation/replyReveal';
import { styleInfo } from '../conversation/styles';
import { keepAll } from '../theme/text';
import { colors, radius, typography } from '../theme/tokens';

type ConversationScreenProps = {
  conversation: LocalConversation;
  serverHistory?: boolean;
  onBack: () => void;
  onSettings: () => void;
  // 없으면 입력창 대신 안내를 보여준다(끝난 대화·개발용 예시).
  onSend?: (content: SentContent) => void;
  onSendText?: (text: string) => Promise<boolean>;
  initialDraft?: string;
  draftLocked?: boolean;
  sendNotice?: string;
  wireContent?: boolean;
  replyReveal?: { messageId: string; plan: ReplyRevealPlan };
  onReplyRevealed?: (messageId: string) => void;
  onOpenDiary?: () => void;
  memoryDiaryAction?: (ids: string[]) => (() => void) | undefined;
  // 03 시트를 열 때 선택한 말풍선의 ID를 넘긴다.
  onViewSent?: (messageId: string) => void;
  // 서버와 연결되면 넘긴다(05 일기 초안으로 이동). 없으면 준비 중이다.
  onWrapUp?: () => void;
  // 09 오류 줄의 동작(메시지 고치기·다시 시도). 없으면 준비 중이다.
  onErrorAction?: (messageId: string) => void;
  // 11 위험 내용 안내 카드. 언제 보일지는 부모가 정한다.
  showSafety?: boolean;
  onCloseSafety?: () => void;
};

// 01 대화 (F1): 날짜 옆 배지로 이 대화의 방식을 보여 준다.
// 끝난 대화(status: closed)는 입력창 없이 읽기만 한다.
export function ConversationScreen({
  conversation,
  serverHistory = false,
  onBack,
  onSettings,
  onSend,
  onSendText,
  initialDraft,
  draftLocked,
  sendNotice,
  wireContent = false,
  replyReveal,
  onReplyRevealed,
  onOpenDiary,
  memoryDiaryAction,
  onViewSent,
  onWrapUp,
  onErrorAction,
  showSafety = false,
  onCloseSafety,
}: ConversationScreenProps) {
  const scroll = useRef<ScrollView>(null);
  const [viewingId, setViewingId] = useState<string>();
  const selected = conversation.messages.find((m) => m.id === viewingId);
  const content = selected?.sentContent;
  const info = styleInfo(conversation.style);
  const closed = conversation.status === 'closed';
  const hasUserMessage = conversation.messages.some((m) => m.from === 'user');

  return (
    // 아래쪽 안전 영역은 하단 탭 바가 맡는다.
    <SafeAreaView style={styles.screen} edges={['top']}>
      <TopBar
        title={closed ? '지난 대화' : '오늘의 대화'}
        onBack={onBack}
        onSettings={onSettings}
      />
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <ScrollView
          ref={scroll}
          accessibilityLabel="대화 메시지"
          style={styles.flex}
          contentContainerStyle={styles.content}
          keyboardShouldPersistTaps="handled"
          onContentSizeChange={() =>
            scroll.current?.scrollToEnd({ animated: !replyReveal })
          }
        >
          <View style={styles.dateRow}>
            <Text style={[typography.caption, styles.tertiary]}>
              {formatDay(conversation.startedAt)}
            </Text>
            <Badge tone="neutral" label={info.label} />
          </View>
          {!serverHistory && <ChatBubble hug from="ai" text={info.greeting} />}
          {conversation.messages.map((message) => (
            <Message
              key={message.id}
              message={message}
              nativeReply={!!onSendText && message.from === 'ai'}
              reveal={
                replyReveal?.messageId === message.id
                  ? replyReveal.plan
                  : undefined
              }
              onReplyRevealed={onReplyRevealed}
              onOpenMemoryDiary={
                message.memorySourceIds &&
                memoryDiaryAction?.(message.memorySourceIds)
              }
              onViewSent={
                message.sentContent || (serverHistory && message.masked)
                  ? () => setViewingId(message.id)
                  : onViewSent && (() => onViewSent(message.id))
              }
              onErrorAction={onErrorAction && (() => onErrorAction(message.id))}
            />
          ))}
          {showSafety && onCloseSafety && (
            <SafetyCard onClose={onCloseSafety} />
          )}
          {!closed && conversation.processing && (
            <Processing step={conversation.processing} />
          )}
        </ScrollView>

        {sendNotice && (
          <Text
            accessibilityRole="alert"
            style={[typography.caption, styles.notice]}
          >
            {sendNotice}
          </Text>
        )}
        {serverHistory ? (
          onOpenDiary ? (
            <View style={styles.wrapUp}>
              <Button
                variant="tonal"
                label="완성한 일기 보기"
                onPress={onOpenDiary}
                style={styles.wrapUpButton}
              />
            </View>
          ) : (
            <Text style={[typography.caption, styles.notice]}>
              PC에서 보낸 대화 이력 · 읽기 전용
            </Text>
          )
        ) : closed ? (
          onOpenDiary ? (
            <View style={styles.wrapUp}>
              <Button
                variant="tonal"
                label="완성한 일기 보기"
                onPress={onOpenDiary}
                style={styles.wrapUpButton}
              />
            </View>
          ) : (
            <Text style={[typography.caption, styles.notice]}>
              끝난 대화는 읽기만 할 수 있어요.
            </Text>
          )
        ) : (
          <>
            {hasUserMessage && (
              <View style={styles.wrapUp}>
                <Button
                  variant="tonal"
                  label={onSendText ? '일기 완성' : '여기까지, 일기로 정리하기'}
                  disabled={!onWrapUp}
                  onPress={onWrapUp}
                  style={styles.wrapUpButton}
                />
                {!onWrapUp && !onSendText && (
                  <Badge tone="neutral" label="준비 중" />
                )}
              </View>
            )}
            {onSendText ? (
              <Composer
                onSendText={onSendText}
                initialDraft={initialDraft}
                draftLocked={draftLocked}
              />
            ) : onSend ? (
              <Composer onSend={onSend} />
            ) : (
              <Text style={[typography.caption, styles.notice]}>
                개발용 예시 대화에는 보낼 수 없어요.
              </Text>
            )}
          </>
        )}
      </KeyboardAvoidingView>
      {serverHistory && selected && (
        <BottomSheet visible onClose={() => setViewingId(undefined)}>
          <Text accessibilityRole="header" style={typography.titleMedium}>
            서버에 보낸 문장
          </Text>
          <Text selectable style={typography.bodyMedium}>
            {selected.text}
          </Text>
          <Button
            fullWidth
            variant="secondary"
            label="닫기"
            onPress={() => setViewingId(undefined)}
          />
        </BottomSheet>
      )}
      {content && (
        <SentContentSheet
          key={viewingId}
          visible
          localReview={!wireContent}
          {...content}
          onClose={() => setViewingId(undefined)}
        />
      )}
    </SafeAreaView>
  );
}

function Message({
  message,
  nativeReply,
  reveal,
  onReplyRevealed,
  onViewSent,
  onOpenMemoryDiary,
  onErrorAction,
}: {
  message: LocalMessage;
  nativeReply: boolean;
  reveal?: ReplyRevealPlan;
  onReplyRevealed?: (messageId: string) => void;
  onViewSent?: () => void;
  onOpenMemoryDiary?: () => void;
  onErrorAction?: () => void;
}) {
  const [progress, setProgress] = useState<{
    plan: ReplyRevealPlan;
    end: number;
  }>();
  const end = reveal
    ? progress?.plan === reveal
      ? progress.end
      : revealedReplyEnd(reveal, 0)
    : undefined;
  const revealing = end !== undefined && end < message.text.length;
  const { id } = message;
  useEffect(() => {
    const plan = reveal;
    if (!plan) return;
    let startedAt: number | undefined;
    let previousEnd = revealedReplyEnd(plan, 0);
    const tick = (now: number) => {
      startedAt ??= now;
      const elapsed = now - startedAt;
      const nextEnd = revealedReplyEnd(plan, elapsed);
      if (nextEnd !== previousEnd) {
        previousEnd = nextEnd;
        setProgress({ plan, end: nextEnd });
      }
      if (elapsed >= plan.duration) onReplyRevealed?.(id);
      else frame = requestAnimationFrame(tick);
    };
    let frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [id, onReplyRevealed, reveal]);

  const isUser = message.from === 'user';
  const sources = message.memorySources ?? 0;
  const error = message.error ? errorView(message.error) : undefined;

  // 09: 답을 받았지만 보여줄 수 없을 때는 AI 말풍선 대신 카드
  if (!isUser && error?.kind === 'hidden_reply')
    return (
      <View style={styles.hiddenReply}>
        <View style={styles.hiddenHead}>
          <AlertIcon width={16} height={16} color={colors.textPrimary} />
          <Text style={[typography.bodyStrong, styles.primary]}>
            {error.title}
          </Text>
        </View>
        <Text style={[typography.caption, styles.secondary, keepAll]}>
          {error.text}
        </Text>
        <Button
          fullWidth
          variant="secondary"
          label={error.action}
          disabled={!onErrorAction}
          onPress={onErrorAction}
          style={styles.retryButton}
        />
        {!onErrorAction && <Badge tone="neutral" label="준비 중" />}
      </View>
    );

  let meta = null;
  if (isUser && (error?.kind === 'blocked' || error?.kind === 'failed'))
    meta = (
      <View style={styles.errorBox}>
        <AlertIcon width={16} height={16} color={colors.statusDanger} />
        <View style={styles.errorBody}>
          <Text style={[typography.caption, styles.danger, keepAll]}>
            {error.text}
          </Text>
          {onErrorAction ? (
            <Pressable
              accessibilityRole="button"
              hitSlop={8}
              onPress={onErrorAction}
            >
              <Text style={[typography.captionStrong, styles.danger]}>
                {error.action}
              </Text>
            </Pressable>
          ) : (
            <View style={styles.meta}>
              <Text style={[typography.captionStrong, styles.danger]}>
                {error.action}
              </Text>
              <Badge tone="neutral" label="준비 중" />
            </View>
          )}
        </View>
      </View>
    );
  else if (isUser && error?.kind === 'retrying')
    meta = (
      <View style={[styles.meta, styles.metaUser]}>
        <RefreshIcon width={12} height={12} color={colors.statusWarning} />
        <Text style={[typography.caption, styles.warning]}>{error.text}</Text>
      </View>
    );
  else if (isUser && message.checking)
    meta = (
      <View style={[styles.meta, styles.metaUser]}>
        <LockIcon width={12} height={12} color={colors.textTertiary} />
        <Text style={[typography.caption, styles.tertiary]}>
          보내기 전 확인 중
        </Text>
      </View>
    );
  else if (isUser && (message.sentContent || message.masked))
    meta = onViewSent ? (
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="보낸 내용 보기"
        onPress={onViewSent}
        hitSlop={6}
        style={[styles.meta, styles.metaUser]}
      >
        <LockIcon width={12} height={12} color={colors.textTertiary} />
        {message.masked && (
          <Text style={[typography.caption, styles.tertiary]}>
            가려서 보냄 ·
          </Text>
        )}
        <Text style={[typography.caption, styles.link]}>보낸 내용 보기</Text>
      </Pressable>
    ) : (
      <View style={[styles.meta, styles.metaUser]}>
        <LockIcon width={12} height={12} color={colors.textTertiary} />
        <Text style={[typography.caption, styles.tertiary]}>
          가려서 보냄 · 보낸 내용 보기
        </Text>
        <Badge tone="neutral" label="준비 중" />
      </View>
    );
  else if (!isUser && sources > 0 && !revealing)
    meta = (
      <View style={styles.meta}>
        <HistoryIcon width={12} height={12} color={colors.textTertiary} />
        {onOpenMemoryDiary ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="참고한 일기 열기"
            onPress={onOpenMemoryDiary}
            hitSlop={6}
          >
            <Text style={[typography.caption, styles.link]}>
              이전 기록 참고
            </Text>
          </Pressable>
        ) : (
          <Text style={[typography.caption, styles.tertiary]}>
            {nativeReply || message.memorySourceIds?.length
              ? '이전 기록 참고'
              : `지난 대화 ${sources}개를 참고했어요`}
          </Text>
        )}
      </View>
    );

  const blocked = error?.kind === 'blocked' || error?.kind === 'failed';
  const bubble = (
    <View
      style={[styles.bubbleWrap, blocked && styles.dimmed]}
      accessibilityLiveRegion={nativeReply && !revealing ? 'polite' : undefined}
      importantForAccessibility={revealing ? 'no-hide-descendants' : undefined}
    >
      <ChatBubble
        hug
        from={message.from}
        text={revealing ? message.text.slice(0, end) : message.text}
        onPress={
          isUser &&
          !message.checking &&
          !error &&
          (message.sentContent || message.masked)
            ? onViewSent
            : undefined
        }
      />
    </View>
  );
  if (!meta && !(nativeReply && sources > 0)) return bubble;
  return (
    <View style={[styles.withMeta, error && styles.withError]}>
      {bubble}
      {meta}
    </View>
  );
}

// 보낸 뒤 처리 단계 카드: 개인정보 가리는 중 → 답변 기다리는 중…
function Processing({ step }: { step: 'masking' | 'waiting' }) {
  const steps = [
    { key: 'masking', label: '개인정보 가리는 중' },
    { key: 'waiting', label: '답변 기다리는 중…' },
  ] as const;
  const current = steps.findIndex((s) => s.key === step);
  return (
    <View
      accessibilityRole="progressbar"
      accessibilityLabel={steps[current].label}
      style={styles.processing}
    >
      {steps.map((s, i) => (
        <View key={s.key} style={styles.step}>
          <View style={styles.stepIcon}>
            {i < current ? (
              <CheckIcon width={16} height={16} color={colors.statusSuccess} />
            ) : (
              <View
                style={[
                  styles.stepDot,
                  i === current ? styles.stepDotNow : styles.stepDotLater,
                ]}
              />
            )}
          </View>
          <Text
            style={
              i === current
                ? [typography.bodyStrong, styles.primary]
                : [typography.bodyMedium, styles.tertiary]
            }
          >
            {s.label}
          </Text>
        </View>
      ))}
    </View>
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
  content: {
    gap: 12,
    paddingHorizontal: 16,
    paddingTop: 12,
    paddingBottom: 16,
  },
  dateRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
  },
  withMeta: {
    gap: 4,
  },
  withError: {
    gap: 6,
  },
  bubbleWrap: {
    alignSelf: 'stretch',
  },
  dimmed: {
    opacity: 0.5,
  },
  errorBox: {
    alignSelf: 'stretch',
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: radius.r12,
    backgroundColor: colors.statusDangerContainer,
  },
  errorBody: {
    flex: 1,
    gap: 6,
  },
  danger: {
    color: colors.statusDanger,
  },
  warning: {
    color: colors.statusWarning,
  },
  hiddenReply: {
    alignSelf: 'flex-start',
    width: 260,
    maxWidth: '100%',
    gap: 8,
    padding: 14,
    borderRadius: radius.r16,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  hiddenHead: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  retryButton: {
    height: 36,
  },
  meta: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
  },
  metaUser: {
    alignSelf: 'flex-end',
  },
  link: {
    color: colors.brandPrimary,
  },
  processing: {
    alignSelf: 'flex-start',
    gap: 8,
    paddingHorizontal: 14,
    paddingVertical: 12,
    borderRadius: radius.r16,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  step: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  stepIcon: {
    width: 16,
    height: 16,
    alignItems: 'center',
    justifyContent: 'center',
  },
  stepDot: {
    width: 10,
    height: 10,
    borderRadius: radius.full,
  },
  stepDotNow: {
    backgroundColor: colors.brandPrimary,
  },
  stepDotLater: {
    borderWidth: 1.5,
    borderColor: colors.textTertiary,
  },
  wrapUp: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingHorizontal: 16,
    paddingVertical: 8,
  },
  wrapUpButton: {
    flex: 1,
    height: 40,
  },
  notice: {
    color: colors.textTertiary,
    textAlign: 'center',
    paddingVertical: 16,
    borderTopWidth: 1,
    borderTopColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  primary: {
    color: colors.textPrimary,
  },
  secondary: {
    color: colors.textSecondary,
  },
  tertiary: {
    color: colors.textTertiary,
  },
});
