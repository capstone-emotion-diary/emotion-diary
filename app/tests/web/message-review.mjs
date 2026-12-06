import { mockAccountLogin } from './auth-fixture.mjs';
// Run against the local Expo web app, e.g. npm start -- --web.
import assert from 'node:assert/strict';
import test from 'node:test';
import { chromium } from 'playwright';

async function openConversation(t) {
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await mockAccountLogin(page);
  await page.goto(process.env.EMOTION_DIARY_WEB_URL ?? 'http://127.0.0.1:8081');
  const button = (name) => page.getByRole('button', { name, exact: true });
  await enterConversation(page);
  const input = page.getByRole('textbox', { name: '메시지 입력' });
  return { page, button, input };
}

async function enterConversation(page, firstLaunch = true) {
  const button = (name) => page.getByRole('button', { name, exact: true });
  if (firstLaunch) await button('건너뛰기').click();
  await page.getByLabel('이메일', { exact: true }).fill('example@example.test');
  await page.getByLabel('비밀번호', { exact: true }).fill('local-test');
  await button('로그인').click();
  await button('새 대화 시작').click();
  await button('이 방식으로 시작').click();
}

async function chooseReviewMode(page, mode) {
  await page.getByRole('button', { name: '설정', exact: true }).last().click();
  await page.getByRole('button', { name: /보내기 전 확인 방식/ }).click();
  await page.getByRole('radio', { name: mode, exact: true }).click();
  await page.getByRole('dialog').waitFor({ state: 'hidden' });
  await page
    .getByRole('button', { name: /보내기 전 확인 방식/ })
    .getByText(mode, { exact: true })
    .waitFor();
  await page.getByRole('button', { name: '뒤로', exact: true }).last().click();
}

async function longPressWord(page, word, picker) {
  const box = await word.boundingBox();
  assert.ok(box);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  try {
    await picker.waitFor();
  } finally {
    await page.mouse.up();
  }
}

test('취소한 원문을 보존하고, 확인한 메시지만 한 번 추가한다', async (t) => {
  const { page, button, input } = await openConversation(t);
  await chooseReviewMode(page, '항상 확인');
  const draft = '  수정 수정\n두 번째 줄 🙂  ';
  await input.fill(draft);
  await button('보내기').click();
  await button('취소').click();
  assert.equal(await input.inputValue(), draft);
  assert.equal(await button('여기까지, 일기로 정리하기').count(), 0);

  // Reopen and mask only the second occurrence. Cancel discards that edit too.
  await button('보내기').click();
  const second = page.getByText('수정', { exact: true }).nth(1);
  await longPressWord(page, second, button('사람(으)로 가리기'));
  await button('사람(으)로 가리기').click();
  await button('취소').click();
  assert.equal(await input.inputValue(), draft);
  const revised = draft + '다시 쓴 문장';
  await input.fill(revised);
  await button('보내기').click();
  await button('이대로 보내기').click();
  await button('여기까지, 일기로 정리하기').waitFor();
  assert.equal(await input.inputValue(), '');
  const bubbles = page
    .getByLabel('대화 메시지', { exact: true })
    .getByText(revised, { exact: true });
  assert.equal(await bubbles.count(), 1);
  assert.equal(await bubbles.textContent(), revised);
  await bubbles.click();
  await page.getByText('확인한 항목이 없어요.', { exact: true }).waitFor();
});

test('민감정보 원문 전송을 고르면 예시와 전송 전 확인에서 같은 결과를 안내한다', async (t) => {
  const { page, button, input } = await openConversation(t);
  await page.setViewportSize({ width: 320, height: 640 });
  await button('설정').last().click();
  await page.getByRole('button', { name: /민감정보 처리/ }).click();
  const health = page.getByRole('radiogroup', {
    name: '건강·정신건강 전송 방식',
  });
  await health.getByRole('radio', { name: '확인 후 원문 보내기' }).click();
  await page.getByText('확인하면 서버에 ‘우울증 약’ 그대로 보내요.').waitFor();
  await button('뒤로').last().click();
  await button('뒤로').last().click();

  const draft = '우울증 약을 챙겼어.';
  await input.fill(draft);
  await button('보내기').click();
  const review = page.getByRole('dialog');
  await review
    .getByText(
      /‘확인 후 원문 보내기’를 선택한 민감표현은 그대로 서버에 전송돼요/,
    )
    .waitFor();
  await button('취소').click();
  assert.equal(await input.inputValue(), draft);
});

test('일반 대화의 도움 안내를 설정에서 끄고 켜며 현재 안내만 닫을 수 있다', async (t) => {
  const { page, button, input } = await openConversation(t);
  const messages = page.getByLabel('대화 메시지', { exact: true });
  const support = page.getByText('혼자 견디지 않아도 돼요', { exact: true });
  const signal = '스스로를 해치고 싶어요.';
  const preference = page.getByRole('button', { name: /위험 내용 안내/ });
  async function switchSupport(from, to) {
    await button('설정').last().click();
    await preference.getByText(from, { exact: true }).waitFor();
    await preference.click();
    await preference.getByText(to, { exact: true }).waitFor();
    await button('뒤로').last().click();
  }
  async function send(text) {
    await input.fill(text);
    await button('보내기').click();
    await messages.getByText(text, { exact: true }).waitFor();
  }
  const enabled = '켜짐 · 기기에서 도움을 요청하는 표현을 확인해요';
  await switchSupport(enabled, '꺼짐');
  await send(signal);
  assert.equal(await support.count(), 0);
  await switchSupport('꺼짐', enabled);
  await support.waitFor();
  await button('닫기').click();
  await support.waitFor({ state: 'hidden' });
  await send('잠깐 쉬었어요.');
  assert.equal(await support.count(), 0);
  await send('지금 ' + signal);
  await support.waitFor();
});

test('서로 다르게 가린 두 말풍선은 각각 확정한 문장과 가림 항목만 보여준다', async (t) => {
  const { page, button, input } = await openConversation(t);
  await chooseReviewMode(page, '항상 확인');
  const messages = page.getByLabel('대화 메시지', { exact: true });
  const first = { word: '민지', type: '사람', rest: '첫째 기록' };
  const second = { word: '별빛병원', type: '기관', rest: '둘째 기록' };

  for (const entry of [first, second]) {
    await input.fill(`${entry.word} ${entry.rest}`);
    await button('보내기').click();
    const picker = button(`${entry.type}(으)로 가리기`);
    await longPressWord(page, button(entry.word), picker);
    await picker.click();
    await button('이대로 보내기').click();
    await messages
      .getByText(`${entry.type} ${entry.rest}`, { exact: true })
      .waitFor();
  }

  async function inspect(entry, other) {
    await messages
      .getByRole('button', { name: `${entry.type} ${entry.rest}`, exact: true })
      .click();
    const sheet = page.getByRole('dialog');
    await sheet.getByText('대화에 보낸 문장', { exact: true }).waitFor();
    const cover = sheet.getByRole('button', {
      name: `${entry.type}, 가린 표시`,
      exact: true,
    });
    await cover.waitFor();
    assert.ok((await sheet.innerText()).includes(entry.rest.split(' ')[0]));
    assert.equal(await sheet.getByText(entry.word, { exact: true }).count(), 1);
    assert.ok(!(await sheet.innerText()).includes(other.word));
    assert.ok(!(await sheet.innerText()).includes(other.rest.split(' ')[0]));
    assert.equal(
      await sheet
        .getByRole('button', { name: `${other.type}, 가린 표시` })
        .count(),
      0,
    );
    await cover.click();
    await sheet
      .getByRole('button', { name: `${entry.type}, 전송용 표현` })
      .click();
    await sheet
      .getByRole('button', { name: `${entry.word}, 원문, 이 폰에만` })
      .waitFor();
    await sheet.getByText('닫기', { exact: true }).click();
    await sheet.waitFor({ state: 'hidden' });
  }
  await inspect(first, second);
  await inspect(second, first);
  await inspect(first, second);
});

test('확인 방식 전환과 재시작 후에도 같은 문장에 선택한 동작을 적용한다', async (t) => {
  const { page, button, input } = await openConversation(t);
  const messages = page.getByLabel('대화 메시지', { exact: true });
  const clear = '오늘 푹 쉬었다.';
  const bubble = messages.getByText(clear, { exact: true });
  const dialog = page.getByRole('dialog');
  const send = async (text) => {
    await input.fill(text);
    await button('보내기').click();
  };

  // 새 설치의 기본값. 일반 문장은 바로 추가된다.
  await send(clear);
  await bubble.waitFor();
  assert.equal(await dialog.count(), 0);
  await chooseReviewMode(page, '항상 확인');
  await send(clear);
  await dialog.getByText('보내기 전에 확인해 주세요').waitFor();
  await button('취소').click();
  assert.equal(await input.inputValue(), clear);
  assert.equal(await bubble.count(), 1);

  // UI에서 저장한 설정이 앱 재로딩 뒤 새 대화에도 적용된다.
  await page.reload();
  await enterConversation(page, false);
  await send(clear);
  await dialog.getByText('보내기 전에 확인해 주세요').waitFor();
  assert.equal(await bubble.count(), 0);
  await button('이대로 보내기').click();
  await bubble.waitFor();

  await chooseReviewMode(page, '애매할 때만 확인');
  await send(clear);
  await bubble.nth(1).waitFor();
  assert.equal(await dialog.count(), 0);

  const ambiguous = '🙂 그 사람이 연락했다.';
  await send(ambiguous);
  await dialog.getByText('그 사람', { exact: true }).waitFor();
  await button('취소').click();
  assert.equal(await input.inputValue(), ambiguous);
  assert.equal(
    await messages.getByText('🙂 사람이 연락했다.', { exact: true }).count(),
    0,
  );
  await button('보내기').click();
  await button('이대로 보내기').click();
  await messages.getByText('🙂 사람이 연락했다.', { exact: true }).waitFor();

  await send('연락처는 me@example.test');
  const email = messages.getByRole('button', {
    name: '연락처는 이메일',
    exact: true,
  });
  await email.waitFor();
  assert.equal(await dialog.count(), 0);
  await email.click();
  await dialog.getByText('대화에 보낸 문장', { exact: true }).waitFor();
  await dialog.getByText('me@example.test', { exact: true }).waitFor();
});
