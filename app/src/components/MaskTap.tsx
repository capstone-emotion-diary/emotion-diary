import { useState } from 'react';
import { Pressable, StyleSheet, Text } from 'react-native';

import { maskColors, radius, typography, type MaskType } from '../theme/tokens';

type MaskTapProps = {
  label: string;
  type: MaskType;
  // 서버에 보낸 값. 예: [PERSON_001]
  sent: string;
  // 원문. 이 폰 화면에만 보인다.
  original: string;
};

const VIEWS = ['cover', 'sent', 'original'] as const;
const HINTS = {
  cover: '가린 표시',
  sent: '서버에 보낸 값',
  original: '원문, 이 폰에만',
} as const;

// Figma MaskTap 컴포넌트: 보낸 문장 속 가린 부분.
// 누를 때마다 가린 표시(사람 A) → 서버에 보낸 값([PERSON_001]) → 원문 → 다시 가린 표시.
export function MaskTap({ label, type, sent, original }: MaskTapProps) {
  const [view, setView] = useState(0);
  const palette = maskColors[type];
  const now = VIEWS[view];
  const text = now === 'cover' ? label : now === 'sent' ? sent : original;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${text}, ${HINTS[now]}`}
      accessibilityHint="눌러서 다음 보기로 바꾸기"
      onPress={() => setView((v) => (v + 1) % VIEWS.length)}
      style={[
        styles.tap,
        { backgroundColor: palette.bg, borderColor: palette.fg },
      ]}
    >
      <Text style={[typography.captionStrong, { color: palette.fg }]}>
        {text}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  tap: {
    minWidth: 64,
    minHeight: 23,
    paddingHorizontal: 10,
    borderWidth: 1,
    borderRadius: radius.r8,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
