import type { LocalConversation } from '../conversation/local';
import type { DiaryEntry, RestoredSpan } from '../diary/types';
import type { PeopleEntity } from '../people/labels';

// 개발용 미리보기 예시. __DEV__ 일 때만 화면에 연결한다.
// 이름·문장은 Figma 화면에 있는 가상 예시만 쓴다(실제 일기·실제 사람 이름 금지).

// 07 인물 목록 (Figma 6:338)
export const samplePeople: PeopleEntity[] = [
  {
    id: 'sample-person-2',
    type: 'PERSON',
    name: '이서연',
    token: '[PERSON_002]',
    status: 'provisional',
    aliases: ['서연'],
  },
  {
    id: 'sample-person-1',
    type: 'PERSON',
    name: '김수정',
    token: '[PERSON_001]',
    status: 'confirmed',
    aliases: ['수정이', '수정'],
  },
  {
    id: 'sample-person-3',
    type: 'PERSON',
    name: '이수정',
    token: '[PERSON_003]',
    status: 'confirmed',
    aliases: ['수정'],
  },
  {
    id: 'sample-org-1',
    type: 'ORGANIZATION',
    name: '중앙대학교',
    token: '[ORG_001]',
    status: 'confirmed',
    aliases: ['학교'],
  },
  {
    id: 'sample-phone-1',
    type: 'PHONE',
    name: '010-1234-5678',
    token: '[PHONE_001]',
    status: 'confirmed',
    aliases: [],
  },
  {
    id: 'sample-address-1',
    type: 'ADDRESS',
    name: '합정역 3번 출구',
    token: '[ADDRESS_001]',
    status: 'confirmed',
    aliases: [],
  },
];

// 본문에서 text가 처음 나오는 자리를 밑줄 부분으로 표시한다.
function restoredAt(
  body: string,
  text: string,
  type: RestoredSpan['type'],
  sentAs: string,
): RestoredSpan {
  const start = body.indexOf(text);
  return { start, end: start + text.length, type, sentAs };
}

const promiseBody =
  '어제 수정이가 연락했다. 우울증 때문에 저번에 잡은 약속을 못 가겠다고 한다. ' +
  '보람이랑 셋이 합정역 3번 출구에서 보기로 했는데 아쉽다. ' +
  '지난번에도 약속 때문에 서운했던 적이 있어서 그 마음이 다시 올라왔다.\n\n' +
  '그래도 많이 힘든가 보다. 내일은 먼저 안부를 물어봐야겠다.';

// 04 일기 목록(5:214)·04-1 일기 달력(66:651)·05 일기 초안·확정(5:298).
// Figma 달력이 2025년 11월(1일이 토요일)이라 같은 날짜를 쓴다.
export const sampleDiaries: DiaryEntry[] = [
  {
    id: 'sample-diary-1112',
    date: new Date(2025, 10, 12),
    title: '미뤄진 약속',
    body: promiseBody,
    status: 'draft',
    sourceCount: 6,
    restored: [
      restoredAt(promiseBody, '우울증', 'SENSITIVE', '건강 문제'),
      restoredAt(promiseBody, '합정역 3번 출구', 'ADDRESS', '주소 A'),
    ],
  },
  {
    id: 'sample-diary-1110',
    date: new Date(2025, 10, 10),
    title: '오랜만의 저녁',
    body: '수정이랑 학교 앞에서 저녁을 먹었다. 다음 주 토요일에 등산 가기로 했다.',
    status: 'stale',
    sourceCount: 4,
    restored: [],
  },
  {
    id: 'sample-diary-1108',
    date: new Date(2025, 10, 8),
    title: '조금 지친 하루',
    body: '과제가 몰려서 하루 종일 도서관에 있었다. 저녁엔 서연이랑 통화하며 기분이 나아졌다.',
    status: 'confirmed',
    sourceCount: 5,
    restored: [],
  },
];

// 01 대화(4:5)와 10 대화 목록(18:499). 끝난 대화 미리보기 문장도 Figma 카드에 있는 것만 쓴다.
export const sampleConversations: LocalConversation[] = [
  {
    id: 'sample-conversation-1112',
    startedAt: new Date(2025, 10, 12, 21, 20),
    lastAt: new Date(2025, 10, 12, 21, 41),
    style: 'guided',
    status: 'active',
    processing: 'waiting',
    pendingCount: 1,
    messages: [
      {
        id: 'sample-message-1',
        from: 'user',
        text: '어제 수정이가 연락했어. 걔가 우울증 때문에 약속을 못 가겠대. 보람이랑 셋이 합정역 3번 출구에서 보기로 했는데',
        masked: true,
      },
      {
        id: 'sample-message-2',
        from: 'ai',
        text: '수정이가 몸이 힘들어서 못 온다니 걱정도 되고, 셋이 만나기로 한 약속이 미뤄져서 서운하기도 했겠어요.',
        memorySources: 1,
      },
      {
        id: 'sample-message-3',
        from: 'user',
        text: '응 좀 서운했어. 근데 무슨 사정이 있었겠지 싶기도 해',
      },
    ],
  },
  {
    id: 'sample-conversation-1110',
    startedAt: new Date(2025, 10, 10, 20, 0),
    style: 'guided',
    status: 'closed',
    diary: { status: 'stale', title: '오랜만의 저녁' },
    messages: [
      {
        id: 'sample-message-4',
        from: 'user',
        text: '수정이랑 학교 앞에서 저녁을 먹었다. 다음 주 토요일에 등산 가기로 했다.',
        masked: true,
      },
    ],
  },
  {
    id: 'sample-conversation-1108',
    startedAt: new Date(2025, 10, 8, 22, 0),
    style: 'listening',
    status: 'closed',
    diary: { status: 'confirmed', title: '조금 지친 하루' },
    messages: [
      {
        id: 'sample-message-5',
        from: 'user',
        text: '과제가 몰려서 하루 종일 도서관에 있었다. 저녁엔 서연이랑 통화했다.',
        masked: true,
      },
    ],
  },
  {
    id: 'sample-conversation-1105',
    startedAt: new Date(2025, 10, 5, 23, 0),
    style: 'comforting',
    status: 'closed',
    diary: { status: 'none' },
    messages: [
      {
        id: 'sample-message-6',
        from: 'user',
        text: '오늘은 그냥 피곤해서 일찍 잘래',
      },
    ],
  },
];
