import assert from 'node:assert/strict';
import test from 'node:test';

import { restoreNovemberSample } from '../src/dev/novemberDiary.ts';

const row = {
  entry_id: 'entry-campus-2026-11-03',
  session_id: 'campus-2026-11-03',
  registry_id: 'campus-november-fixture',
  masked_title: '타이머가 7분 12초에서 멈췄다',
  masked_text:
    '5분짜리 시연을 7분 12초 동안 했다. [PERSON_001]이 손을 쫙 폈을 때는 일기 제목도 못 정해서 그냥 ‘제목’이라고 썼다. 다음번엔 로그인부터 해 놓자. 비밀번호를 두 번 치는 것까지 보여줄 이유는 없었다.',
  allowed_entity_refs: [{ token: '[PERSON_001]', type: 'PERSON' }],
};

test('11월 3일 시연 원문과 이름 위치를 복원하고 서버 본문을 보존한다', () => {
  const display = restoreNovemberSample(row, 'demo', 'demo');
  const [name] = display.restored;
  assert.equal(display.body.slice(name.start, name.end), '김수정');
  assert.equal(display.body.replace('김수정', name.token), row.masked_text);
});

test('시연 빌드와 계정, 보관된 원본이 모두 일치할 때만 예시 이름을 표시한다', () => {
  assert.equal(restoreNovemberSample(row, 'demo', undefined), undefined);
  assert.equal(restoreNovemberSample(row, 'other', 'demo'), undefined);
  for (const change of [
    { entry_id: 'other' },
    { session_id: 'other' },
    { registry_id: 'other' },
    { masked_text: row.masked_text + ' 수정' },
    { masked_title: '수정' },
    { allowed_entity_refs: [] },
  ]) {
    assert.equal(
      restoreNovemberSample({ ...row, ...change }, 'demo', 'demo'),
      undefined,
    );
  }
});
