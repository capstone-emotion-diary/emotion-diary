import { useRef } from 'react';
import {
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { Badge } from '../components/Badge';
import { ChatBubble } from '../components/ChatBubble';
import { Composer } from '../components/Composer';
import { TopBar } from '../components/TopBar';
import { formatDay, type LocalConversation } from '../conversation/local';
import { styleInfo } from '../conversation/styles';
import { colors, typography } from '../theme/tokens';

type ConversationScreenProps = {
  conversation: LocalConversation;
  onBack: () => void;
  onSend: (text: string) => void;
  onSettings: () => void;
};

// 01 대화: 날짜 옆 배지로 이 대화의 방식을 보여 준다.
// 서버 연결 전이라 보낸 말만 쌓이고 AI 답변은 아직 오지 않는다.
export function ConversationScreen({
  conversation,
  onBack,
  onSend,
  onSettings,
}: ConversationScreenProps) {
  const scroll = useRef<ScrollView>(null);
  const info = styleInfo(conversation.style);

  return (
    // 아래쪽 안전 영역은 하단 탭 바가 맡는다.
    <SafeAreaView style={styles.screen} edges={['top']}>
      <TopBar title="오늘의 대화" onBack={onBack} onSettings={onSettings} />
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
            <Text style={[typography.caption, styles.date]}>
              {formatDay(conversation.startedAt)}
            </Text>
            <Badge tone="neutral" label={info.label} />
          </View>
          <ChatBubble hug from="ai" text={info.greeting} />
          {conversation.messages.map((message) => (
            <ChatBubble
              hug
              key={message.id}
              from={message.from}
              text={message.text}
            />
          ))}
        </ScrollView>
        <Composer onSend={onSend} />
      </KeyboardAvoidingView>
    </SafeAreaView>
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
  date: {
    color: colors.textTertiary,
  },
});
