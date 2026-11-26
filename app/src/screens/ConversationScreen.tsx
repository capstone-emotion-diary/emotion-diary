import { useRef } from 'react';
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

import CheckIcon from '../assets/icons/check.svg';
import HistoryIcon from '../assets/icons/history.svg';
import LockIcon from '../assets/icons/lock.svg';
import { Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { ChatBubble } from '../components/ChatBubble';
import { Composer } from '../components/Composer';
import { TopBar } from '../components/TopBar';
import {
  formatDay,
  type LocalConversation,
  type LocalMessage,
} from '../conversation/local';
import { styleInfo } from '../conversation/styles';
import { colors, radius, typography } from '../theme/tokens';

type ConversationScreenProps = {
  conversation: LocalConversation;
  onBack: () => void;
  onSettings: () => void;
  // 없으면 입력창 대신 안내를 보여준다(끝난 대화·개발용 예시).
  onSend?: (text: string) => void;
  // 03 보낸 내용 보기가 생기면 넘긴다. 없으면 "보낸 내용 보기"는 준비 중이다.
  onViewSent?: (messageId: string) => void;
  // 서버와 연결되면 넘긴다(05 일기 초안으로 이동). 없으면 준비 중이다.
  onWrapUp?: () => void;
};

// 01 대화 (F1): 날짜 옆 배지로 이 대화의 방식을 보여 준다.
// 서버 연결 전이라 지금은 보낸 말만 쌓이고 AI 답변·처리 단계·기억 사용 표시는 오지 않는다.
// 끝난 대화(status: closed)는 입력창 없이 읽기만 한다.
export function ConversationScreen({
  conversation,
  onBack,
  onSettings,
  onSend,
  onViewSent,
  onWrapUp,
}: ConversationScreenProps) {
  const scroll = useRef<ScrollView>(null);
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
          style={styles.flex}
          contentContainerStyle={styles.content}
          keyboardShouldPersistTaps="handled"
          onContentSizeChange={() => scroll.current?.scrollToEnd()}
        >
          <View style={styles.dateRow}>
            <Text style={[typography.caption, styles.tertiary]}>
              {formatDay(conversation.startedAt)}
            </Text>
            <Badge tone="neutral" label={info.label} />
          </View>
          <ChatBubble hug from="ai" text={info.greeting} />
          {conversation.messages.map((message) => (
            <Message
              key={message.id}
              message={message}
              onViewSent={onViewSent && (() => onViewSent(message.id))}
            />
          ))}
          {!closed && conversation.processing && (
            <Processing step={conversation.processing} />
          )}
        </ScrollView>

        {closed ? (
          <Text style={[typography.caption, styles.notice]}>
            끝난 대화는 읽기만 할 수 있어요.
          </Text>
        ) : (
          <>
            {hasUserMessage && (
              <View style={styles.wrapUp}>
                <Button
                  variant="tonal"
                  label="여기까지, 일기로 정리하기"
                  disabled={!onWrapUp}
                  onPress={onWrapUp}
                  style={styles.wrapUpButton}
                />
                {!onWrapUp && <Badge tone="neutral" label="준비 중" />}
              </View>
            )}
            {onSend ? (
              <Composer onSend={onSend} />
            ) : (
              <Text style={[typography.caption, styles.notice]}>
                개발용 예시 대화에는 보낼 수 없어요.
              </Text>
            )}
          </>
        )}
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

function Message({
  message,
  onViewSent,
}: {
  message: LocalMessage;
  onViewSent?: () => void;
}) {
  const isUser = message.from === 'user';
  const sources = message.memorySources ?? 0;
  const meta =
    isUser && message.masked ? (
      <View style={[styles.meta, styles.metaUser]}>
        <LockIcon width={12} height={12} color={colors.textTertiary} />
        <Text style={[typography.caption, styles.tertiary]}>가려서 보냄 ·</Text>
        {onViewSent ? (
          <Pressable
            accessibilityRole="button"
            hitSlop={8}
            onPress={onViewSent}
          >
            <Text style={[typography.captionStrong, styles.link]}>
              보낸 내용 보기
            </Text>
          </Pressable>
        ) : (
          <>
            <Text style={[typography.caption, styles.tertiary]}>
              보낸 내용 보기
            </Text>
            <Badge tone="neutral" label="준비 중" />
          </>
        )}
      </View>
    ) : !isUser && sources > 0 ? (
      <View style={styles.meta}>
        <HistoryIcon width={12} height={12} color={colors.textTertiary} />
        <Text style={[typography.caption, styles.tertiary]}>
          지난 대화 {sources}개를 참고했어요
        </Text>
      </View>
    ) : null;

  if (!meta) return <ChatBubble hug from={message.from} text={message.text} />;
  return (
    <View style={styles.withMeta}>
      <ChatBubble hug from={message.from} text={message.text} />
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
  tertiary: {
    color: colors.textTertiary,
  },
});
