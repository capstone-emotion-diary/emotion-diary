import { Platform, type TextStyle } from 'react-native';

// 사용자 글처럼 줄을 직접 나눌 수 없는 한국어 문단을 단어 단위로 줄바꿈한다.
// 웹은 CSS word-break: keep-all, iOS는 Text의 lineBreakStrategyIOS="hangul-word"를 함께 쓴다.
// Android는 아직 글자 단위로 줄바꿈될 수 있다.
export const keepAll = (
  Platform.OS === 'web' ? { wordBreak: 'keep-all' } : {}
) as TextStyle;

// 웹 입력칸의 기본 포커스 테두리를 없앤다(둘러싼 카드 테두리가 대신 포커스를 보여줄 때만 쓴다).
// RN 타입에는 outlineStyle 'none'이 없어서 웹에서만 넣는다.
export const noWebOutline = (Platform.OS === 'web'
  ? { outlineStyle: 'none' }
  : {}) as unknown as TextStyle;
