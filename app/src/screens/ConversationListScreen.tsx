import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { TopBar } from '../components/TopBar';
import { formatDay, type LocalConversation } from '../conversation/local';
import { styleInfo } from '../conversation/styles';
import { colors, radius, typography } from '../theme/tokens';

type ConversationListScreenProps = {
  conversations: LocalConversation[];
  onStartNew: () => void;
  onOpen: (id: string) => void;
  onSettings: () => void;
};

// 10 대화 목록: 대화 탭 첫 화면. "새 대화 시작"은 01-0 방식 선택 시트를 연다.
// 지금은 이번 실행에서 시작한 대화만 보인다(끝난 대화·서버 목록은 연결 전).
export function ConversationListScreen({
  conversations,
  onStartNew,
  onOpen,
  onSettings,
}: ConversationListScreenProps) {
  return (
    // 아래쪽 안전 영역은 하단 탭 바가 맡는다.
    <SafeAreaView style={styles.screen} edges={['top']}>
      <TopBar title="대화" onSettings={onSettings} />
      <ScrollView style={styles.flex} contentContainerStyle={styles.content}>
        {conversations.length === 0 ? (
          <View style={styles.empty}>
            <Text style={[typography.bodyLarge, styles.emptyTitle]}>
              아직 대화가 없어요
            </Text>
            <Text style={[typography.bodyMedium, styles.emptyText]}>
              새 대화를 시작해 오늘 있었던 일을 들려주세요.
            </Text>
          </View>
        ) : (
          <>
            <Text style={[typography.captionStrong, styles.section]}>
              진행 중 · {conversations.length}
            </Text>
            {conversations.map((item) => (
              <ConversationCard
                key={item.id}
                conversation={item}
                onPress={() => onOpen(item.id)}
              />
            ))}
          </>
        )}
      </ScrollView>
      <View style={styles.actions}>
        <Button fullWidth label="새 대화 시작" onPress={onStartNew} />
      </View>
    </SafeAreaView>
  );
}

function ConversationCard({
  conversation,
  onPress,
}: {
  conversation: LocalConversation;
  onPress: () => void;
}) {
  const userMessages = conversation.messages.filter((m) => m.from === 'user');
  const last = userMessages[userMessages.length - 1];
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      style={({ pressed }) => [styles.card, pressed && styles.pressed]}
    >
      <View style={styles.cardHead}>
        <Text style={[typography.caption, styles.tertiary]}>
          {formatDay(conversation.startedAt)}
        </Text>
        <Badge label="진행 중" />
      </View>
      <Text style={[typography.titleSmall, styles.cardTitle]}>오늘의 대화</Text>
      <Text numberOfLines={1} style={[typography.bodyMedium, styles.secondary]}>
        {last ? last.text : '아직 보낸 말이 없어요'}
      </Text>
      <Text style={[typography.caption, styles.tertiary]}>
        발언 {userMessages.length}개 · {styleInfo(conversation.style).label}
      </Text>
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
    color: colors.textTertiary,
  },
  empty: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
  },
  emptyTitle: {
    color: colors.textPrimary,
  },
  emptyText: {
    color: colors.textSecondary,
    textAlign: 'center',
  },
  card: {
    gap: 6,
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
    justifyContent: 'space-between',
  },
  cardTitle: {
    color: colors.textPrimary,
  },
  secondary: {
    color: colors.textSecondary,
  },
  tertiary: {
    color: colors.textTertiary,
  },
  actions: {
    paddingHorizontal: 16,
    paddingVertical: 12,
  },
});
