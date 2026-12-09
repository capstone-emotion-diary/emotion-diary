import type { LocalConversation } from '../conversation/local';
import type {
  MaskedPart,
  MaskItem,
  SentContent,
  WhoCheck,
} from '../conversation/sendCheck';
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

// 02-1 보내기 전 확인(54:632)·02 인물 확인(4:127)·03 보낸 내용 보기(4:264)
export const sampleSendText =
  '어제 수정이가 연락했어. 걔가 우울증 때문에 약속을 못 가겠대. 보람이랑 셋이 합정역 3번 출구에서 보기로 했는데';

export const sampleSendParts: MaskedPart[] = [
  { kind: 'text', text: '어제' },
  {
    kind: 'mask',
    id: 'p1',
    label: '사람 A',
    type: 'PERSON',
    sent: '[PERSON_001]',
    original: '수정이',
  },
  { kind: 'text', text: '가 연락했어.' },
  {
    kind: 'mask',
    id: 'p2',
    label: '사람 A',
    type: 'PERSON',
    sent: '[PERSON_001]',
    original: '걔',
  },
  { kind: 'text', text: '가' },
  {
    kind: 'mask',
    id: 's1',
    label: '건강 문제',
    type: 'SENSITIVE',
    sent: '건강 문제',
    original: '우울증',
  },
  { kind: 'text', text: '때문에 약속을 못 가겠대.' },
  { kind: 'suggestion', id: 'g1', text: '보람' },
  { kind: 'text', text: '이랑 셋이' },
  {
    kind: 'mask',
    id: 'a1',
    label: '주소 A',
    type: 'ADDRESS',
    sent: '[ADDRESS_001]',
    original: '합정역 3번 출구',
  },
  { kind: 'text', text: '에서 보기로 했는데' },
];

export const sampleSendItems: MaskItem[] = [
  { id: 'p1', label: '사람 A', type: 'PERSON', detail: '김수정 (수정이 · 걔)' },
  {
    id: 's1',
    label: '건강 문제',
    type: 'SENSITIVE',
    detail: '우울증 · 뜻만 남김',
  },
  { id: 'a1', label: '주소 A', type: 'ADDRESS', detail: '합정역 3번 출구' },
];

export const sampleWho: WhoCheck = {
  partId: 'p1',
  surface: '수정이',
  quote: '어제 수정이가 연락했어. 걔가 저번에 잡은 약속을 못 가겠대',
  candidates: [
    {
      entityId: 'sample-person-1',
      name: '김수정',
      aliases: ['수정이', '수정'],
      confirmed: true,
      lastSeen: new Date(2025, 10, 10),
    },
    {
      entityId: 'sample-person-3',
      name: '이수정',
      aliases: ['수정'],
      confirmed: false,
      lastSeen: new Date(2025, 9, 28),
    },
  ],
};

// 03은 보람을 직접 가린 뒤 보낸 상태다.
export const sampleSentParts: SentContent['parts'] = sampleSendParts.map(
  (part) =>
    part.kind === 'suggestion'
      ? {
          kind: 'mask',
          id: 'p3',
          label: '사람 B',
          type: 'PERSON',
          sent: '[PERSON_002]',
          original: '보람',
        }
      : part,
);

export const sampleSentItems: MaskItem[] = [
  {
    id: 'p1',
    label: '사람 A',
    type: 'PERSON',
    detail: '김수정 (수정이 · 걔)',
    note: '폰에만',
  },
  {
    id: 'p3',
    label: '사람 B',
    type: 'PERSON',
    detail: '보람',
    note: '직접 가림',
  },
  {
    id: 's1',
    label: '건강 문제',
    type: 'SENSITIVE',
    detail: '우울증',
    note: '뜻만 남김',
  },
  {
    id: 'a1',
    label: '주소 A',
    type: 'ADDRESS',
    detail: '합정역 3번 출구',
    note: '폰에만',
  },
];

// 09 오류·재전송(6:576)
export const sampleErrorConversation: LocalConversation = {
  id: 'sample-conversation-errors',
  startedAt: new Date(2025, 10, 12, 21, 0),
  style: 'guided',
  status: 'active',
  messages: [
    {
      id: 'sample-error-1',
      from: 'user',
      text: '서연이 메일 seoyeon at example dot com 으로 보내줘',
      error: 'unmasked_contact',
    },
    {
      id: 'sample-error-2',
      from: 'user',
      text: '내일 다시 얘기해 볼게',
      error: 'http_status_503',
    },
    {
      id: 'sample-error-3',
      from: 'ai',
      text: '',
      error: 'generated_token_not_allowed',
    },
  ],
};

// 11 위험 내용 안내(54:914)
export const sampleSafetyConversation: LocalConversation = {
  id: 'sample-conversation-safety',
  startedAt: new Date(2025, 10, 12, 22, 0),
  style: 'listening',
  status: 'active',
  messages: [
    {
      id: 'sample-safety-1',
      from: 'user',
      text: '요즘 그냥 다 사라지고 싶어. 아무것도 하기 싫고',
      masked: true,
    },
    {
      id: 'sample-safety-2',
      from: 'ai',
      text: '많이 지치셨나 봐요. 그런 마음이 들 만큼 힘든 일이 있었는지 천천히 들려줄 수 있어요?',
    },
  ],
};
