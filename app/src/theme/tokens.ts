import type { TextStyle } from 'react-native';

// Figma 변수(감정 일기 앱 - 프론트 화면)를 그대로 옮긴 디자인 토큰입니다.
export const colors = {
  bgCanvas: '#f6f5f2',
  bgSurface: '#ffffff',
  bgSubtle: '#efede8',
  borderDefault: '#e3e1db',
  borderStrong: '#c9c6be',
  brandPrimary: '#5a5fd8',
  brandPrimaryContainer: '#ececfe',
  brandOnContainer: '#3a3ea8',
  textPrimary: '#1e1e24',
  textSecondary: '#5f5f6b',
  textTertiary: '#9a99a3',
  textOnPrimary: '#ffffff',
  bubbleAi: '#ffffff',
  bubbleUser: '#5a5fd8',
  statusWarning: '#a55a00',
  statusWarningContainer: '#fff3df',
  statusSuccess: '#1e7f49',
  statusSuccessContainer: '#e6f5ec',
  statusDanger: '#c93838',
  statusDangerContainer: '#fdecec',
} as const;

// 가림 표시(MaskCover) 종류별 색입니다.
export const maskColors = {
  PERSON: { fg: '#2f5bd3', bg: '#e6eeff' },
  ORG: { fg: '#1e7f49', bg: '#e3f4e9' },
  PHONE: { fg: '#b35a00', bg: '#ffeed8' },
  EMAIL: { fg: '#8a3fc7', bg: '#f3e8fd' },
  ADDRESS: { fg: '#0f766e', bg: '#d5f5f0' },
  SENSITIVE: { fg: '#be185d', bg: '#fce7f3' },
} as const;

export type MaskType = keyof typeof maskColors;

export const radius = {
  r8: 8,
  r12: 12,
  r16: 16,
  r20: 20,
  full: 999,
} as const;

export const fonts = {
  regular: 'NotoSansKR_400Regular',
  medium: 'NotoSansKR_500Medium',
  bold: 'NotoSansKR_700Bold',
} as const;

// Figma 글자 간격 -1% 를 px 로 바꿉니다.
function textStyle(
  fontFamily: string,
  fontSize: number,
  lineHeight: number,
): TextStyle {
  return {
    fontFamily,
    fontSize,
    lineHeight,
    letterSpacing: -fontSize * 0.01,
  };
}

export const typography = {
  titleLarge: textStyle(fonts.bold, 22, 30),
  titleMedium: textStyle(fonts.bold, 18, 26),
  titleSmall: textStyle(fonts.medium, 16, 24),
  bodyLarge: textStyle(fonts.regular, 16, 24),
  bodyMedium: textStyle(fonts.regular, 14, 21),
  bodyStrong: textStyle(fonts.medium, 14, 21),
  labelMedium: textStyle(fonts.medium, 13, 18),
  caption: textStyle(fonts.regular, 12, 17),
  captionStrong: textStyle(fonts.medium, 12, 17),
} as const;
