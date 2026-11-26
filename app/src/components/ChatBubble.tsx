import {
  Pressable,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';

import { keepAll } from '../theme/text';
import { colors, typography } from '../theme/tokens';

type ChatBubbleProps = {
  from: 'user' | 'ai';
  text: string;
  // 대화 화면처럼 글 길이에 맞춰 줄이고 싶을 때. 기본은 Figma의 고정 너비 248.
  hug?: boolean;
  onPress?: () => void;
};

// Figma ChatBubble 컴포넌트: 너비 248, 말한 쪽 아래 모서리만 6.
export function ChatBubble({
  from,
  text,
  hug = false,
  onPress,
}: ChatBubbleProps) {
  const { width } = useWindowDimensions();
  const isAi = from === 'ai';
  const Bubble = onPress ? Pressable : View;
  return (
    <Bubble
      onPress={onPress}
      onLongPress={onPress}
      accessibilityRole={onPress ? 'button' : undefined}
      accessibilityHint={onPress ? '보낸 내용 보기' : undefined}
      style={[
        styles.bubble,
        isAi ? styles.ai : styles.user,
        hug && { width: undefined, maxWidth: Math.min(248, width * 0.82) },
      ]}
    >
      {/* 한국어가 단어 중간에서 줄바꿈되지 않게 한다(웹 keep-all, iOS hangul-word). */}
      <Text
        lineBreakStrategyIOS="hangul-word"
        style={[
          typography.bodyMedium,
          keepAll,
          { color: isAi ? colors.textPrimary : colors.textOnPrimary },
        ]}
      >
        {text}
      </Text>
    </Bubble>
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
