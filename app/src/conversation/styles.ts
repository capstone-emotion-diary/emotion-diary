import type { FC } from 'react';
import type { SvgProps } from 'react-native-svg';

import EarIcon from '../assets/icons/ear.svg';
import HeartIcon from '../assets/icons/heart.svg';
import MessageQuestionIcon from '../assets/icons/message-question.svg';

// 서버 세션 생성 요청의 style 값과 같다(docs/conversation-styles.md).
export type ConversationStyle = 'guided' | 'listening' | 'comforting';

export const DEFAULT_STYLE: ConversationStyle = 'guided';

type StyleInfo = {
  key: ConversationStyle;
  label: string;
  // 시트 선택지 설명. 한국어가 단어 중간에서 줄바꿈되지 않게 줄을 직접 나눈다.
  description: string;
  // 대화 화면 첫 인사. 다독이기·들어주기는 먼저 질문하지 않는다.
  greeting: string;
  Icon: FC<SvgProps>;
};

export const conversationStyles: readonly StyleInfo[] = [
  {
    key: 'guided',
    label: '같이 떠올리기',
    description: '무슨 얘기부터 할지 모를 때\n질문으로 함께 떠올려요',
    greeting: '안녕하세요. 오늘 하루는 어땠어요?',
    Icon: MessageQuestionIcon,
  },
  {
    key: 'listening',
    label: '들어주기',
    description: '하고 싶은 말을 편하게 이어가세요\n질문은 막힐 때만 해요',
    greeting: '안녕하세요. 하고 싶은 이야기를 편하게 들려주세요.',
    Icon: EarIcon,
  },
  {
    key: 'comforting',
    label: '다독이기',
    description: '마음을 알아주는 말로 들어드려요\n먼저 묻거나 조언하지 않아요',
    greeting: '안녕하세요. 오늘 있었던 일, 마음 가는 대로 들려주세요.',
    Icon: HeartIcon,
  },
];

export function styleInfo(style: ConversationStyle): StyleInfo {
  const info = conversationStyles.find((item) => item.key === style);
  if (!info) throw new Error('invalid_conversation_style');
  return info;
}
