import { useState } from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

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

// 01-0 대화 방식 선택: 10 대화 목록의 "새 대화 시작"에서 아래로부터 올라오는 시트.
export function ConversationStyleSheet({
  visible,
  onCancel,
  ...props
}: ConversationStyleSheetProps) {
  return (
    <Modal
      visible={visible}
      transparent
      animationType="fade"
      statusBarTranslucent
      onRequestClose={onCancel}
    >
      {/* 열 때마다 새로 그려 지난번 선택으로 다시 시작한다. */}
      {visible && <SheetBody {...props} onCancel={onCancel} />}
    </Modal>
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
  const insets = useSafeAreaInsets();

  return (
    <View style={styles.root}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="닫기"
        style={styles.scrim}
        disabled={starting}
        onPress={onCancel}
      />
      <View style={[styles.sheet, { paddingBottom: 24 + insets.bottom }]}>
        <View style={styles.handle} />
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
              disabled={starting}
              selected={selected === item.key}
              onPress={() => {
                if (!starting) setSelected(item.key);
              }}
            />
          ))}
        </View>
        <View style={styles.note}>
          <InfoIcon width={16} height={16} color={colors.textTertiary} />
          <Text style={[typography.caption, styles.noteText]}>
            {'대화 중에는 상단의 대화 방식에서 바꿀 수 있어요.'}
          </Text>
        </View>
        {preview && (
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
            label={
              changing
                ? starting
                  ? '적용 중…'
                  : '적용'
                : starting
                  ? '대화 시작 중…'
                  : '이 방식으로 시작'
            }
            disabled={starting}
            onPress={() => onStart(selected)}
            style={styles.start}
          />
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    justifyContent: 'flex-end',
  },
  scrim: {
    ...StyleSheet.absoluteFill,
    backgroundColor: 'rgba(20, 20, 26, 0.45)',
  },
  sheet: {
    gap: 16,
    paddingTop: 12,
    paddingHorizontal: 20,
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    backgroundColor: colors.bgSurface,
  },
  handle: {
    alignSelf: 'center',
    width: 36,
    height: 4,
    borderRadius: 2,
    backgroundColor: colors.borderStrong,
  },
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
