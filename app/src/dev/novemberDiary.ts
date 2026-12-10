// Authored, fictional November demo entries. Match the complete published text
// before displaying the original wording, including the nickname on November 10.
type Sample = { title: string; body: string; name: string; token: string };

const samples: Record<string, Sample | undefined> = {
  '2026-11-03': {
    title: '타이머가 7분 12초에서 멈췄다',
    body: '5분짜리 시연을 7분 12초 동안 했다. 김수정이 손을 쫙 폈을 때는 일기 제목도 못 정해서 그냥 ‘제목’이라고 썼다. 다음번엔 로그인부터 해 놓자. 비밀번호를 두 번 치는 것까지 보여줄 이유는 없었다.',
    name: '김수정',
    token: '[PERSON_001]',
  },
  '2026-11-10': {
    title: '읽음 1',
    body: '설명 두 군데를 자른 시연 영상을 팀 채팅에 올렸다. 수정이가 읽고도 답이 없으니 내가 너무 많이 잘랐나 싶어 자꾸 채팅방을 열었다. 긴 버전도 만들어 뒀지만 둘 다 보내면 헷갈릴 것 같아서 그냥 뒀다.',
    name: '수정이',
    token: '[PERSON_001]',
  },
  '2026-11-12': {
    title: '같은 이름, 다른 배터리',
    body: '토요일에 사진동아리 이수정과 출사를 가기로 했다. 지난번엔 빈 배터리 두 개를 들고 갔으니 이번엔 헷갈리지 말아야지. 파란 테이프가 붙은 건 충전이 끝났고, 오늘 꽂아야 할 건 검은 배터리다.',
    name: '이수정',
    token: '[PERSON_002]',
  },
  '2026-11-14': {
    title: '카메라까지 챙겼는데',
    body: '신발 끈까지 묶었을 때 몸이 안 좋아서 출사를 미루자는 연락이 왔다. 이수정한테 알겠다고 했고 정말 화가 난 건 아니다. 그래도 한 시간 더 잘 수 있었는데. 모처럼 배터리를 두 개 다 챙긴 게 아까워서 집 앞 세탁소 간판을 찍었다.',
    name: '이수정',
    token: '[PERSON_002]',
  },
  '2026-11-16': {
    title: '이어폰이 없었단다',
    body: '김수정은 지난주에 도서관에서 이어폰이 없어서 채팅만 읽었다고 했다. 오늘 영상을 보고는 짧은 게 낫단다. 긴 버전을 혼자 세 번이나 돌려 본 게 좀 웃겼다. 파일은 그대로 두고 창만 닫았다.',
    name: '김수정',
    token: '[PERSON_001]',
  },
  '2026-11-20': {
    title: '한 장만 더 보내 줘',
    body: '이수정한테 세탁소 간판 사진을 보냈더니 폰으로 찍은 줄 알았단다. 배터리를 두 개나 들고 찍은 건데. 한 장 더 보내 달라기에 폴더를 열었지만 그날 찍은 건 정말 그 한 장뿐이었다.',
    name: '이수정',
    token: '[PERSON_002]',
  },
  '2026-11-26': {
    title: '4분 48초',
    body: '빔 화면이 파래졌는데 연습 때 봤던 색이라 손이 먼저 입력 버튼으로 갔다. 마지막 말을 마치자 김수정이 앞줄에서 폰을 돌려 보여 줬다. 4분 48초. 무슨 질문을 받았는지보다 그 숫자가 더 선명하다. 끝나고 제일 먼저 든 생각은 학식 아직 하겠다는 거였다. 지금 둘이 돈가스 먹으러 가는 길이다.',
    name: '김수정',
    token: '[PERSON_001]',
  },
  '2026-11-28': {
    title: '이번엔 두 장',
    body: '미뤘던 출사를 이수정과 다녀왔다. 세탁소 간판은 낮이라 불이 꺼져 있었다. 그래도 한 장 찍고 유리문에 겹쳐 보이는 우리 운동화도 찍었다. 이번에는 한 장 더 보여 줄 게 있다.',
    name: '이수정',
    token: '[PERSON_002]',
  },
};

export function restoreNovemberSample(
  row: {
    entry_id: string;
    session_id: string;
    registry_id: string;
    masked_title: string | null;
    masked_text: string;
    allowed_entity_refs: { token: string; type: string }[];
  },
  account: string,
  demoAccount: string | undefined,
) {
  if (
    !demoAccount ||
    account !== demoAccount ||
    row.registry_id !== 'campus-november-fixture' ||
    row.entry_id !== 'entry-' + row.session_id ||
    !row.session_id.startsWith('campus-2026-11-')
  )
    return;
  const sample = samples[row.session_id.slice('campus-'.length)];
  if (
    !sample ||
    row.masked_title !== sample.title ||
    row.masked_text !== sample.body.replace(sample.name, sample.token) ||
    !row.allowed_entity_refs.some(
      (ref) => ref.type === 'PERSON' && ref.token === sample.token,
    )
  )
    return;
  const start = sample.body.indexOf(sample.name);
  return {
    title: sample.title,
    body: sample.body,
    complete: true,
    restored: [
      {
        start,
        end: start + sample.name.length,
        token: sample.token,
        type: 'PERSON' as const,
      },
    ],
  };
}
