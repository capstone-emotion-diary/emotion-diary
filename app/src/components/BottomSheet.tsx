import type { ReactNode } from 'react';
import { Modal, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { colors } from '../theme/tokens';

type BottomSheetProps = {
  visible: boolean;
  onClose: () => void;
  children: ReactNode;
};

// 아래에서 올라오는 시트 틀(02-1·02·03). 01-0 방식 선택 시트와 같은 모양.
// 내용이 길면 시트 안에서 스크롤한다.
export function BottomSheet({ visible, onClose, children }: BottomSheetProps) {
  const insets = useSafeAreaInsets();
  return (
    <Modal
      visible={visible}
      transparent
      animationType="fade"
      statusBarTranslucent
      onRequestClose={onClose}
    >
      <View style={styles.root}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="닫기"
          style={styles.scrim}
          onPress={onClose}
        />
        <View style={[styles.sheet, { marginTop: insets.top + 40 }]}>
          <ScrollView
            contentContainerStyle={[
              styles.content,
              { paddingBottom: 24 + insets.bottom },
            ]}
          >
            <View style={styles.handle} />
            {children}
          </ScrollView>
        </View>
      </View>
    </Modal>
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
    flexShrink: 1,
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    backgroundColor: colors.bgSurface,
    boxShadow: '0px -4px 24px rgba(0, 0, 0, 0.12)',
  },
  content: {
    gap: 16,
    paddingTop: 12,
    paddingHorizontal: 20,
  },
  handle: {
    alignSelf: 'center',
    width: 36,
    height: 4,
    borderRadius: 2,
    backgroundColor: colors.borderStrong,
  },
});
