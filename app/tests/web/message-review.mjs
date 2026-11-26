// Run against the local Expo web app, e.g. npm start -- --web.
import assert from 'node:assert/strict';
import test from 'node:test';
import { chromium } from 'playwright';

test('취소한 원문을 보존하고, 확인한 메시지만 한 번 추가한다', async (t) => {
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
  const draft = '  수정 수정\n두 번째 줄 🙂  ';
  await input.fill(draft);
  await button('보내기').click();
  await button('취소').click();
  assert.equal(await input.inputValue(), draft);
  assert.equal(await button('여기까지, 일기로 정리하기').count(), 0);

  // Reopen and mask only the second occurrence. Cancel discards that edit too.
  await button('보내기').click();
  const second = page.getByText('수정', { exact: true }).nth(1);
  const box = await second.boundingBox();
  assert.ok(box);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.getByRole('button', { name: '사람(으)로 가리기' }).waitFor();
  await page.mouse.up();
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
});
