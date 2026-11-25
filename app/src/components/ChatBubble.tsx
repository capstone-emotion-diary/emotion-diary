import { StyleSheet, Text, View } from 'react-native';

import { colors, typography } from '../theme/tokens';

type ChatBubbleProps = {
  from: 'user' | 'ai';
  text: string;
};

// Figma ChatBubble 컴포넌트: 너비 248, 말한 쪽 아래 모서리만 6.
export function ChatBubble({ from, text }: ChatBubbleProps) {
  const isAi = from === 'ai';
  return (
    <View style={[styles.bubble, isAi ? styles.ai : styles.user]}>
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
  user: {
    alignSelf: 'flex-end',
    backgroundColor: colors.bubbleUser,
    borderBottomLeftRadius: 18,
    borderBottomRightRadius: 6,
  },
});
