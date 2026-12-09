import { useSafetyPreferences } from '../settings/SafetyPreferences';
import { useSettings } from '../settings/SettingsContext';
import { shouldOfferSupport } from '../conversation/safety';
import { useRef, useState } from 'react';
import {
  Keyboard,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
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
import { MemorySheet } from '../components/MemorySheet';
import { Composer } from '../components/Composer';
import { SafetyCard } from '../components/SafetyCard';
import { TopBar } from '../components/TopBar';
import {
  formatDay,
  type LocalConversation,
  type LocalMessage,
} from '../conversation/local';
import type { PreparedSend, SentContent } from '../conversation/sendCheck';
import { errorView } from '../conversation/errors';
import { ConversationStyleSheet } from '../components/ConversationStyleSheet';
import { styleInfo, type ConversationStyle } from '../conversation/styles';
import { keepAll } from '../theme/text';
import {
  GENERALIZATION_DESCRIPTION,
  GENERALIZATION_LABEL,
} from '../settings/generalizationText';
import { colors, radius, typography } from '../theme/tokens';

type ConversationScreenProps = {
  conversation: LocalConversation;
  serverHistory?: boolean;
  connected?: boolean;
  onChangeStyle?: (style: ConversationStyle) => Promise<void>;
  onBack: () => void;
  onSettings: () => void;
  // 없으면 입력창 대신 안내를 보여준다(끝난 대화·개발용 예시).
  onSend?: (turn: PreparedSend) => Promise<void>;
  onRetry?: () => void;
  onPreviewSend?: (content: SentContent) => void;
  // 03 시트를 열 때 선택한 말풍선의 ID를 넘긴다.
  onViewSent?: (messageId: string) => void;
  // 서버와 연결되면 넘긴다(05 일기 초안으로 이동). 없으면 준비 중이다.
  onWrapUp?: () => void;
  onCloseSession?: () => void;
  onLoadHistory?: () => void;
  onEditRejected?: (edit: boolean) => void;
  onRegenerate?: () => void;
  onNewConversation?: () => void;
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
  connected = false,
  onChangeStyle,
  onBack,
  onSettings,
  onSend,
  onRetry,
  onPreviewSend,
  onViewSent,
  onWrapUp,
  onCloseSession,
  onLoadHistory,
  onEditRejected,
  onRegenerate,
  onNewConversation,
  onErrorAction,
  showSafety = false,
  onCloseSafety,
}: ConversationScreenProps) {
  const scroll = useRef<ScrollView>(null);
  const [memory, setMemory] = useState<{ turnId?: string }>();
  const [viewingId, setViewingId] = useState<string>();
  const selected = conversation.messages.find((m) => m.id === viewingId);
  const content = selected?.sentContent;
  const { enabled: safetyEnabled } = useSafetyPreferences();
  const { generalization, generalizationReady, setGeneralization } =
    useSettings();
  const [dismissed, setDismissed] = useState<string>();
  const latest = [...conversation.messages]
    .reverse()
    .find((message) => message.from === 'user');
  const localText =
    latest?.sentContent?.parts
      .map((p) => (p.kind === 'text' ? p.text : p.original))
      .join('') ??
    latest?.text ??
    '';
  const offerSupport =
    !serverHistory &&
    latest &&
    latest.id !== dismissed &&
    safetyEnabled &&
    shouldOfferSupport(localText);
  const info = styleInfo(conversation.style);
  const closed = conversation.status === 'closed';
  const [choosingStyle, setChoosingStyle] = useState(false);
  const [styleError, setStyleError] = useState<string>();
  const busy = Boolean(
    conversation.processing ||
    conversation.pendingCount ||
    conversation.historyState ||
    conversation.closing ||
    conversation.changingStyle,
  );

  async function applyStyle(style: ConversationStyle) {
    if (!onChangeStyle || busy) return;
    setStyleError(undefined);
    try {
      await onChangeStyle(style);
      setChoosingStyle(false);
    } catch {
      setStyleError('대화 방식을 바꾸지 못했어요. 다시 시도해 주세요.');
    }
  }

  const hasUserMessage = conversation.messages.some((m) => m.from === 'user');
  // 끝낸 대화는 다시 열 수 없어서, 처음 끝낼 때는 한 번 더 묻는다.
  const [confirmingClose, setConfirmingClose] = useState(false);

  return (
    // 아래쪽 안전 영역은 하단 탭 바가 맡는다.
    <SafeAreaView style={styles.screen} edges={['top']}>
      <TopBar
        title={closed ? '지난 대화' : '오늘의 대화'}
        onBack={onBack}
        onSettings={onSettings}
      />
      {onChangeStyle && !closed && (
        <View style={styles.generalizationRow}>
          <Text style={[typography.bodyStrong, styles.primary]}>대화 방식</Text>
          <Button
            variant="tonal"
            label={info.label}
            disabled={busy || !!conversation.closeError}
            onPress={() => {
              Keyboard.dismiss();
              setStyleError(undefined);
              setChoosingStyle(true);
            }}
          />
        </View>
      )}
      {Platform.OS === 'android' && !closed && onSend && (
        <View style={styles.generalizationRow}>
          <View style={styles.generalizationText}>
            <Text style={[typography.bodyStrong, styles.primary]}>
              {GENERALIZATION_LABEL}
            </Text>
            <Text style={[typography.caption, styles.tertiary, keepAll]}>
              {GENERALIZATION_DESCRIPTION}
            </Text>
          </View>
          <Switch
            accessibilityLabel={GENERALIZATION_LABEL}
            accessibilityHint="다음 메시지부터 적용해요"
            value={generalization === true}
            disabled={!generalizationReady}
            onValueChange={setGeneralization}
          />
        </View>
      )}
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
          onLayout={() => {
            if (Platform.OS === 'android' && Keyboard.isVisible())
              scroll.current?.scrollToEnd({ animated: false });
          }}
          onContentSizeChange={() => scroll.current?.scrollToEnd()}
        >
          <View style={styles.dateRow}>
            <Text style={[typography.caption, styles.tertiary]}>
              {conversation.undated
                ? '이전 대화'
                : formatDay(conversation.startedAt)}
            </Text>
            {(!onChangeStyle || closed) && (
              <Badge tone="neutral" label={info.label} />
            )}
          </View>
          {connected && closed && (
            <Button
              variant="secondary"
              label="대화 기억 관리"
              onPress={() => setMemory({})}
            />
          )}
          {conversation.preview && (
            <Text style={[typography.caption, styles.tertiary]}>
              웹 개발 미리보기 · 메시지는 이 기기에만 표시돼요.
            </Text>
          )}
          {!serverHistory && (
            <ChatBubble
              hug
              from="ai"
              text={
                styleInfo(conversation.initialStyle ?? conversation.style)
                  .greeting
              }
            />
          )}
          {conversation.messages.map((message) => (
            <Message
              key={message.id}
              message={message}
              onMemory={
                connected &&
                message.from === 'ai' &&
                message.id.endsWith('-reply')
                  ? () => setMemory({ turnId: message.id.slice(0, -6) })
                  : undefined
              }
              onViewSent={
                message.sentContent || (serverHistory && message.masked)
                  ? () => setViewingId(message.id)
                  : onViewSent && (() => onViewSent(message.id))
              }
              onErrorAction={onErrorAction && (() => onErrorAction(message.id))}
            />
          ))}
          {(offerSupport || (showSafety && onCloseSafety)) && (
            <SafetyCard
              onClose={() => {
                setDismissed(latest?.id);
                onCloseSafety?.();
              }}
            />
          )}
          {conversation.processing && !!conversation.replyPreview && (
            <ChatBubble from="ai" text={conversation.replyPreview} />
          )}
          {!closed && conversation.processing && !conversation.replyPreview && (
            <Processing step={conversation.processing} />
          )}
          {conversation.historyState === 'loading' && (
            <Text>대화를 불러오는 중이에요.</Text>
          )}
          {conversation.historyState === 'failed' && (
            <Button label="대화 다시 불러오기" onPress={onLoadHistory} />
          )}
          {conversation.closeError && (
            <Text>종료 여부를 확인하지 못했어요. 다시 종료를 눌러 주세요.</Text>
          )}
          {conversation.sendError && (
            <View style={styles.errorBody}>
              <Text
                accessibilityRole="alert"
                style={[typography.caption, styles.danger]}
              >
                {conversation.sendError}
              </Text>
              {conversation.recovery?.kind === 'regenerate' ? (
                <Button
                  label={`추가 비용 가능성에 동의하고 다시 생성 (시도 ${conversation.recovery.attempt})`}
                  variant="secondary"
                  disabled={!!conversation.processing}
                  onPress={onRegenerate}
                />
              ) : conversation.recovery?.kind === 'edit' ? (
                <>
                  <Button
                    label="메시지 고치기"
                    variant="secondary"
                    onPress={() => onEditRejected?.(true)}
                  />
                  <Button
                    label="이 메시지 취소"
                    variant="ghost"
                    onPress={() => onEditRejected?.(false)}
                  />
                </>
              ) : conversation.recovery?.kind === 'new' ? (
                <Button label="새 대화 시작" onPress={onNewConversation} />
              ) : (
                <Button
                  label="다시 시도"
                  variant="secondary"
                  disabled={!!conversation.processing}
                  onPress={onRetry}
                />
              )}
            </View>
          )}
        </ScrollView>

        {serverHistory ? (
          <Text style={[typography.caption, styles.notice]}>
            PC에서 보낸 대화 이력 · 읽기 전용
          </Text>
        ) : closed &&
          !hasUserMessage &&
          !conversation.historyState &&
          onNewConversation ? (
          // 말 없이 끝난 대화는 읽을 것이 없으니 새 대화로 안내한다.
          <View style={styles.footer}>
            <Text style={[typography.caption, styles.tertiary]}>
              이 대화는 끝났어요. 새 대화에서 이야기를 이어가 주세요.
            </Text>
            <Button
              fullWidth
              label="새 대화 시작"
              onPress={onNewConversation}
            />
          </View>
        ) : closed ? (
          <Text style={[typography.caption, styles.notice]}>
            끝난 대화는 읽기만 할 수 있어요.
          </Text>
        ) : (
          <>
            {/* 아직 보낸 말이 없으면 끝낼 이유가 없다. 뒤로 가면 대화가 남는다. */}
            {onCloseSession && (hasUserMessage || conversation.closeError) && (
              <Button
                label={
                  conversation.closeError
                    ? '대화 종료 다시 시도'
                    : '일기 없이 대화 끝내기'
                }
                variant="ghost"
                disabled={Boolean(
                  conversation.changingStyle ||
                  conversation.processing ||
                  conversation.pendingCount ||
                  conversation.historyState ||
                  conversation.closing,
                )}
                onPress={() => {
                  // 종료 재시도는 이미 확인을 받은 뒤라 바로 보낸다.
                  if (conversation.closeError) onCloseSession();
                  else {
                    Keyboard.dismiss();
                    setConfirmingClose(true);
                  }
                }}
              />
            )}
            {hasUserMessage && (
              <View style={styles.wrapUp}>
                <Button
                  variant="tonal"
                  label="여기까지, 일기로 정리하기"
                  disabled={!onWrapUp || busy}
                  onPress={onWrapUp}
                  style={styles.wrapUpButton}
                />
                {!onWrapUp && <Badge tone="neutral" label="준비 중" />}
              </View>
            )}
            {onSend ? (
              <Composer
                key={conversation.editedDraft?.requestId ?? 'composer'}
                initialText={conversation.editedDraft?.text}
                sessionId={conversation.id}
                onSend={onSend}
                disabled={Boolean(
                  conversation.changingStyle ||
                  conversation.processing ||
                  conversation.pendingCount ||
                  conversation.historyState ||
                  conversation.closing ||
                  conversation.closeError,
                )}
              />
            ) : onPreviewSend ? (
              <Composer onPreviewSend={onPreviewSend} disabled={busy} />
            ) : (
              <Text style={[typography.caption, styles.notice]}>
                개발용 예시 대화에는 보낼 수 없어요.
              </Text>
            )}
          </>
        )}
      </KeyboardAvoidingView>
      {choosingStyle && (
        <ConversationStyleSheet
          visible
          purpose="change"
          initialStyle={conversation.style}
          starting={!!conversation.changingStyle}
          error={styleError}
          preview={!!conversation.preview}
          onCancel={() => {
            if (!conversation.changingStyle) setChoosingStyle(false);
          }}
          onStart={applyStyle}
        />
      )}
      {confirmingClose && onCloseSession && (
        <BottomSheet visible onClose={() => setConfirmingClose(false)}>
          <Text
            accessibilityRole="header"
            style={[typography.titleMedium, styles.primary]}
          >
            일기 없이 대화를 끝낼까요?
          </Text>
          <Text style={[typography.bodyMedium, styles.secondary, keepAll]}>
            끝낸 대화는 다시 이어갈 수 없고 읽기만 할 수 있어요. 나중에 이어서
            쓰고 싶다면 뒤로 가기만 해도 대화가 그대로 남아 있어요.
          </Text>
          <View style={styles.sheetActions}>
            <Button
              variant="secondary"
              label="계속 대화하기"
              onPress={() => setConfirmingClose(false)}
            />
            <Button
              label="대화 끝내기"
              onPress={() => {
                setConfirmingClose(false);
                onCloseSession();
              }}
            />
          </View>
        </BottomSheet>
      )}
      {memory && (
        <MemorySheet
          sessionId={conversation.id}
          turnId={memory.turnId}
          onClose={() => setMemory(undefined)}
        />
      )}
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
          localReview={conversation.preview}
          {...content}
          onClose={() => setViewingId(undefined)}
        />
      )}
    </SafeAreaView>
  );
}

function Message({
  message,
  onMemory,
  onViewSent,
  onErrorAction,
}: {
  message: LocalMessage;
  onMemory?: () => void;
  onViewSent?: () => void;
  onErrorAction?: () => void;
}) {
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
  else if (!isUser && sources > 0)
    meta = (
      <Pressable
        style={styles.meta}
        accessibilityRole="button"
        disabled={!onMemory}
        onPress={onMemory}
      >
        <HistoryIcon width={12} height={12} color={colors.textTertiary} />
        <Text style={[typography.caption, styles.tertiary]}>
          AI에 제공된 참고 후보 {sources}개
        </Text>
      </Pressable>
    );

  const blocked = error?.kind === 'blocked' || error?.kind === 'failed';
  const bubble = (
    <View style={[styles.bubbleWrap, blocked && styles.dimmed]}>
      <ChatBubble
        hug
        from={message.from}
        text={message.text}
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
  if (!meta) return bubble;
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
  generalizationRow: {
    minHeight: 48,
    paddingHorizontal: 16,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    backgroundColor: colors.bgCanvas,
  },
  generalizationText: {
    flex: 1,
    gap: 2,
    paddingVertical: 6,
    paddingRight: 12,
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
  footer: {
    gap: 12,
    paddingHorizontal: 16,
    paddingVertical: 16,
    alignItems: 'center',
    borderTopWidth: 1,
    borderTopColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  sheetActions: {
    flexDirection: 'row',
    gap: 8,
    justifyContent: 'flex-end',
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
