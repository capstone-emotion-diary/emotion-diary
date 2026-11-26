// Run against the local Expo web app, e.g. npm start -- --web.
import assert from 'node:assert/strict';
import test from 'node:test';
import { chromium } from 'playwright';

async function openConversation(t) {
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await page.goto(process.env.EMOTION_DIARY_WEB_URL ?? 'http://127.0.0.1:8081');
  const button = (name) => page.getByRole('button', { name, exact: true });
  await button('건너뛰기').click();
  await page.getByLabel('이메일', { exact: true }).fill('example@example.test');
  await page.getByLabel('비밀번호', { exact: true }).fill('local-test');
  await button('로그인').click();
  await button('새 대화 시작').click();
  await button('이 방식으로 시작').click();
  const input = page.getByRole('textbox', { name: '메시지 입력' });
  return { page, button, input };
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
  await page.getByText('가린 항목이 없어요.', { exact: true }).waitFor();
});

test('서로 다르게 가린 두 말풍선은 각각 확정한 문장과 가림 항목만 보여준다', async (t) => {
  const { page, button, input } = await openConversation(t);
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
    await sheet.getByText('보내기 전 확인한 문장', { exact: true }).waitFor();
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
