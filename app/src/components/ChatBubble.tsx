import { StyleSheet, Text, View } from 'react-native';

import { colors, typography } from '../theme/tokens';

type ChatBubbleProps = {
  from: 'user' | 'ai';
  text: string;
  // 대화 화면처럼 글 길이에 맞춰 줄이고 싶을 때. 기본은 Figma의 고정 너비 248.
  hug?: boolean;
};

// Figma ChatBubble 컴포넌트: 너비 248, 말한 쪽 아래 모서리만 6.
export function ChatBubble({ from, text, hug = false }: ChatBubbleProps) {
  const isAi = from === 'ai';
  return (
    <View
      style={[styles.bubble, isAi ? styles.ai : styles.user, hug && styles.hug]}
    >
      <Text
        style={[
          typography.bodyMedium,
          { color: isAi ? colors.textPrimary : colors.textOnPrimary },
        ]}
      >
        {text}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  bubble: {
    width: 248,
    maxWidth: '100%',
    paddingHorizontal: 14,
    paddingVertical: 10,
    borderTopLeftRadius: 18,
    borderTopRightRadius: 18,
  },
  ai: {
    alignSelf: 'flex-start',
    backgroundColor: colors.bubbleAi,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    borderBottomLeftRadius: 6,
    borderBottomRightRadius: 18,
  },
  hug: {
    width: undefined,
    maxWidth: '82%',
  },
  user: {
    alignSelf: 'flex-end',
    backgroundColor: colors.bubbleUser,
    borderBottomLeftRadius: 18,
    borderBottomRightRadius: 6,
  },
});
