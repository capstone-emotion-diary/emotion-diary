import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import RefreshIcon from '../assets/icons/refresh.svg';
import { Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { TopBar } from '../components/TopBar';
import {
  formatDay,
  formatTime,
  type LocalConversation,
} from '../conversation/local';
import { keepAll } from '../theme/text';
import { colors, radius, typography } from '../theme/tokens';

type ConversationListScreenProps = {
  conversations: LocalConversation[];
  historyPicker?: React.ReactNode;
  onReload?: () => void;
  onStartNew: () => void;
  onOpen: (id: string) => void;
  onSettings: () => void;
  // 서버와 연결되면 넘긴다. 없으면 "다시 보내기"는 준비 중이다.
  onResend?: (id: string) => void;
  // 개발 빌드에서만 넘긴다. Figma 가상 예시를 켜고 끈다.
  devSample?: { showing: boolean; toggle: () => void };
};

// 10 대화 목록: 대화 탭 첫 화면. "새 대화 시작"은 01-0 방식 선택 시트를 연다.
// 기기에 저장된 세션을 복구하고, 대화를 선택할 때 서버 이력과 대조한다.
export function ConversationListScreen({
  conversations,
  onStartNew,
  historyPicker,
  onReload,
  onOpen,
  onSettings,
  onResend,
  devSample,
}: ConversationListScreenProps) {
  const active = conversations.filter((c) => c.status === 'active');
  const closed = conversations.filter((c) => c.status === 'closed');
  return (
    // 아래쪽 안전 영역은 하단 탭 바가 맡는다.
    <SafeAreaView style={styles.screen} edges={['top']}>
      <TopBar title="대화" onSettings={onSettings} />
      <ScrollView style={styles.flex} contentContainerStyle={styles.content}>
        {onReload && (
          <Button label="대화 목록 다시 불러오기" onPress={onReload} />
        )}
        {conversations.length === 0 && !onReload ? (
          <View style={styles.empty}>
            <Text style={[typography.bodyLarge, styles.primary]}>
              아직 대화가 없어요
            </Text>
            <Text
              style={[typography.bodyMedium, styles.secondary, styles.center]}
            >
              새 대화를 시작해 오늘 있었던 일을 들려주세요.
            </Text>
          </View>
        ) : (
          <>
            {active.length > 0 && (
              <Text style={[typography.captionStrong, styles.section]}>
                진행 중 · {active.length}
              </Text>
            )}
            {active.map((item) => (
              <ConversationCard
                key={item.id}
                conversation={item}
                onPress={() => onOpen(item.id)}
                onResend={
                  item.sendError && !item.recovery && onResend
                    ? () => onResend(item.id)
                    : undefined
                }
              />
            ))}
            {closed.length > 0 && (
              <Text style={[typography.captionStrong, styles.section]}>
                끝난 대화
              </Text>
            )}
            {closed.map((item) => (
              <ConversationCard
                key={item.id}
                conversation={item}
                onPress={() => onOpen(item.id)}
              />
            ))}
            {closed.length > 0 && (
              <Text style={[typography.caption, styles.footnote, keepAll]}>
                끝난 대화는 읽기만 할 수 있어요. 일기는 일기 탭에서 고칠 수
                있어요.
              </Text>
            )}
          </>
        )}
        {devSample && (
          <Pressable
            accessibilityRole="button"
            onPress={devSample.toggle}
            style={styles.devToggle}
          >
            <Text style={[typography.caption, styles.tertiary]}>
              {devSample.showing
                ? '개발용 예시 닫기'
                : '개발용 예시 보기 (Figma 가상 예시)'}
            </Text>
          </Pressable>
        )}
      </ScrollView>
      <View style={styles.actions}>
        {historyPicker}
        <Button fullWidth label="새 대화 시작" onPress={onStartNew} />
      </View>
    </SafeAreaView>
  );
}

const diaryBadges = {
  none: { label: '일기 없음', tone: 'neutral' },
  draft: { label: '일기 초안', tone: 'brand' },
  stale: { label: '일기 다시 확정 필요', tone: 'warning' },
  confirmed: { label: '일기 확정됨', tone: 'success' },
} as const;

// 끝난 대화 카드 아래 줄. 확정 일기는 원래 발언을 대신해 기억에 쓰인다.
const diaryNotes = {
  none: '일기로 정리하지 않음',
  draft: '일기 초안 있음',
  stale: '일기 초안 있음',
  confirmed: '기억에서 자동 제외됨',
} as const;

function ConversationCard({
  conversation,
  onPress,
  onResend,
}: {
  conversation: LocalConversation;
  onPress: () => void;
  onResend?: () => void;
}) {
  const userMessages = conversation.messages.filter((m) => m.from === 'user');
  const last = userMessages[userMessages.length - 1];
  const isActive = conversation.status === 'active';
  const diary = conversation.diary?.status ?? 'none';
  const badge = isActive
    ? ({ label: '진행 중', tone: 'brand' } as const)
    : diaryBadges[diary];
  const d = conversation.startedAt;
  const title = isActive
    ? '오늘의 대화'
    : diary === 'none'
      ? '일기 없는 대화'
      : (conversation.diary?.title ??
        `${d.getMonth() + 1}월 ${d.getDate()}일의 일기`);
  const note = isActive
    ? conversation.lastAt && `마지막 ${formatTime(conversation.lastAt)}`
    : diaryNotes[diary];
  const pending = conversation.pendingCount ?? 0;

  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      style={({ pressed }) => [styles.card, pressed && styles.pressed]}
    >
      <View style={styles.cardHead}>
        <Text style={[typography.captionStrong, styles.date]}>
          {conversation.undated
            ? '이전 대화'
            : formatDay(conversation.startedAt)}
        </Text>
        <Badge tone={badge.tone} label={badge.label} />
      </View>
      <Text
        style={[
          typography.titleSmall,
          !isActive && diary === 'none' ? styles.secondary : styles.primary,
        ]}
      >
        {title}
      </Text>
      <Text numberOfLines={1} style={[typography.bodyMedium, styles.secondary]}>
        {last
          ? last.text
          : conversation.historyState
            ? '눌러서 대화 내용을 확인하세요'
            : '아직 보낸 말이 없어요'}
      </Text>
      <Text style={[typography.caption, styles.tertiary]}>
        {conversation.historyState ? '' : `발언 ${userMessages.length}개`}
        {note ? ` · ${note}` : ''}
      </Text>
      {isActive && pending > 0 && (
        <View style={styles.pending}>
          <RefreshIcon width={16} height={16} color={colors.statusWarning} />
          <Text style={[typography.caption, styles.pendingText]}>
            {conversation.sendError
              ? '답변을 기다리는 메시지가 있어요'
              : `보내지 못한 메시지 ${pending}개가 있어요`}
          </Text>
          {onResend ? (
            <Pressable
              accessibilityRole="button"
              hitSlop={8}
              onPress={onResend}
            >
              <Text style={[typography.captionStrong, styles.pendingAction]}>
                다시 보내기
              </Text>
            </Pressable>
          ) : (
            <Text style={[typography.captionStrong, styles.pendingAction]}>
              대화를 열어 확인하세요
            </Text>
          )}
        </View>
      )}
    </Pressable>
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
    flexGrow: 1,
    gap: 12,
    paddingHorizontal: 16,
    paddingTop: 12,
    paddingBottom: 16,
  },
  section: {
    paddingTop: 6,
    color: colors.textTertiary,
  },
  empty: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
  },
  card: {
    gap: 5,
    padding: 16,
    borderRadius: radius.r16,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  pressed: {
    opacity: 0.8,
  },
  cardHead: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  date: {
    flex: 1,
    color: colors.textTertiary,
  },
  pending: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: radius.r12,
    backgroundColor: colors.statusWarningContainer,
  },
  pendingText: {
    flex: 1,
    color: colors.statusWarning,
  },
  pendingAction: {
    color: colors.statusWarning,
  },
  footnote: {
    color: colors.textTertiary,
    textAlign: 'center',
  },
  center: {
    textAlign: 'center',
  },
  devToggle: {
    alignSelf: 'center',
    paddingVertical: 8,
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
  actions: {
    gap: 8,
    paddingHorizontal: 16,
    paddingVertical: 12,
  },
});
