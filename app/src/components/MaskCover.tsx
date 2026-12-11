import { StyleSheet, Text, View } from 'react-native';

import { maskColors, radius, typography, type MaskType } from '../theme/tokens';

type MaskCoverProps = {
  label: string;
  type?: MaskType;
  // true면 종류와 관계없이 글자 길이에 맞춘다(온보딩의 토큰 예시 등).
  fit?: boolean;
};

// 사용자에게 보이는 가림 표시. 종류는 색으로 구분하고, 이름 길이와 무관하게
// 고정 너비(64)를 쓴다. 민감정보(SENSITIVE)만 글자 길이에 맞춘다.
// 실제 토큰([PERSON_001])은 화면에 직접 보이지 않는다.
export function MaskCover({ label, type = 'PERSON', fit }: MaskCoverProps) {
  const palette = maskColors[type];
  const isSensitive = type === 'SENSITIVE';
  return (
    <View
      style={[
        styles.cover,
        isSensitive || fit ? styles.auto : styles.fixed,
        { backgroundColor: palette.bg, borderColor: palette.fg },
      ]}
    >
      <Text
        numberOfLines={1}
        style={[typography.captionStrong, { color: palette.fg }]}
      >
        {label}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  cover: {
    height: 23,
    borderWidth: 1,
    borderRadius: radius.r8,
    alignItems: 'center',
    justifyContent: 'center',
    // Figma drop shadow 0 1 1 rgba(0,0,0,0.12)
    boxShadow: '0px 1px 1px rgba(0, 0, 0, 0.12)',
  },
  fixed: {
    width: 64,
    paddingHorizontal: 4,
  },
  auto: {
    paddingHorizontal: 8,
  },
});
