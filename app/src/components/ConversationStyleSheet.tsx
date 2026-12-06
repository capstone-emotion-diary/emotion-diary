import { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { BottomSheet } from './BottomSheet';

import ChatIcon from '../assets/icons/chat.svg';
import InfoIcon from '../assets/icons/info.svg';
import {
  conversationStyles,
  type ConversationStyle,
} from '../conversation/styles';
import { colors, typography } from '../theme/tokens';
import { Button } from './Button';
import { StyleOption } from './StyleOption';

type ConversationStyleSheetProps = {
  visible: boolean;
  // 지난번에 고른 방식. 시트를 열 때 먼저 선택돼 있다.
  initialStyle: ConversationStyle;
  starting: boolean;
  error?: string;
  preview: boolean;
  purpose?: 'start' | 'change';
  onCancel: () => void;
  onStart: (style: ConversationStyle) => void;
};

export function ConversationStyleSheet({
  visible,
  onCancel,
  ...props
}: ConversationStyleSheetProps) {
  return (
    <BottomSheet visible={visible} onClose={onCancel}>
      {visible && <SheetBody {...props} onCancel={onCancel} />}
    </BottomSheet>
  );
}

function SheetBody({
  initialStyle,
  starting,
  error,
  preview,
  purpose = 'start',
  onCancel,
  onStart,
}: Omit<ConversationStyleSheetProps, 'visible'>) {
  const [selected, setSelected] = useState(initialStyle);
  const changing = purpose === 'change';
  const action = changing ? '적용' : '이 방식으로 시작';
  const progress = changing ? '적용 중…' : '대화 시작 중…';

  return (
    <>
      <View style={styles.titleRow}>
        <ChatIcon width={22} height={22} color={colors.textPrimary} />
        <Text
          accessibilityRole="header"
          style={[typography.titleMedium, styles.title]}
        >
          {changing ? '대화 방식' : '어떻게 이야기할까요?'}
        </Text>
      </View>
      <Text style={[typography.bodyMedium, styles.subtitle]}>
        {changing
          ? '다음 답변부터 선택한 방식으로 이어가요.'
          : '고른 방식으로 대화를 시작해요.\n지난번에 고른 방식이 먼저 선택돼 있어요.'}
      </Text>
      <View accessibilityRole="radiogroup" style={styles.options}>
        {conversationStyles.map((item) => (
          <StyleOption
            key={item.key}
            title={item.label}
            description={item.description}
            Icon={item.Icon}
            selected={selected === item.key}
            disabled={starting}
            onPress={() => setSelected(item.key)}
          />
        ))}
      </View>
      {!changing && (
        <View style={styles.note}>
          <InfoIcon width={16} height={16} color={colors.textTertiary} />
          <Text style={[typography.caption, styles.noteText]}>
            {'대화 중에도 “그냥 들어줘”, “질문해 줘”처럼\n말로 바꿀 수 있어요.'}
          </Text>
        </View>
      )}
      {preview && !changing && (
        <Text style={[typography.caption, styles.subtitle]}>
          웹 개발 미리보기 · 메시지는 이 기기에만 표시돼요.
        </Text>
      )}
      {error && (
        <Text
          accessibilityRole="alert"
          style={[typography.caption, styles.error]}
        >
          {error}
        </Text>
      )}
      <View style={styles.actions}>
        <Button
          variant="secondary"
          label="취소"
          disabled={starting}
          onPress={onCancel}
          style={styles.cancel}
        />
        <Button
          label={starting ? progress : action}
          disabled={starting || (changing && initialStyle === selected)}
          onPress={() => onStart(selected)}
          style={styles.start}
        />
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  titleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  title: {
    color: colors.textPrimary,
  },
  subtitle: {
    color: colors.textSecondary,
  },
  error: {
    color: colors.statusDanger,
  },
  options: {
    gap: 8,
  },
  note: {
    flexDirection: 'row',
    gap: 6,
  },
  noteText: {
    flex: 1,
    color: colors.textTertiary,
  },
  actions: {
    flexDirection: 'row',
    gap: 8,
  },
  cancel: {
    width: 104,
  },
  start: {
    flex: 1,
  },
});
