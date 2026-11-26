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
