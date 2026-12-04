import { mockAccountLogin } from './auth-fixture.mjs';
import assert from 'node:assert/strict';
import test from 'node:test';
import { Buffer } from 'node:buffer';
import { chromium } from 'playwright';

test('PC 이력의 두 턴을 01 대화에서 서버 순서와 좌우 배치로 읽는다', async (t) => {
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 360, height: 800 } });
  const url = new URL(
    process.env.EMOTION_DIARY_WEB_URL ?? 'http://127.0.0.1:8081',
  );
  url.searchParams.set('demo', '1');
  await mockAccountLogin(page);
  await page.goto(url.href);
  const button = (name) => page.getByRole('button', { name, exact: true });
  await button('건너뛰기').click();
  await page.getByLabel('이메일', { exact: true }).fill('example@example.test');
  await page.getByLabel('비밀번호', { exact: true }).fill('local-test');
  await button('로그인').click();
  async function open(value) {
    const [picker] = await Promise.all([
      page.waitForEvent('filechooser'),
      button('PC 대화 이력 열기').click(),
    ]);
    await picker.setFiles({
      name: 'history.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(value)),
    });
  }
  const texts = [
    ['[PERSON_001]와 발표했어요.', '발표하면서 어떤 기분이 들었나요?'],
    ['[PHONE_001]으로 연락했어요.', '전화하고 나니 안심이 됐군요.'],
  ];
  const history = {
    session_id: 'demo',
    style: 'guided',
    status: 'active',
    created_at: '2026-11-27T00:00:00Z',
    turns: texts.map(([text, reply], i) => ({
      request_id: 't' + i,
      user: {
        request_id: 't' + i,
        masked_text: text,
        entity_refs: [
          {
            type: i ? 'PHONE' : 'PERSON',
            token: i ? '[PHONE_001]' : '[PERSON_001]',
          },
        ],
      },
      assistant: { masked_reply: reply },
    })),
  };
  await open({
    ...history,
    turns: [{ ...history.turns[0], request_id: 'wrong' }],
  });
  await page.getByRole('alert').waitFor();
  await open(history);
  const chat = page.getByLabel('대화 메시지', { exact: true });
  const rendered = await chat.innerText();
  let last = -1;
  for (const text of texts.flat()) {
    const pos = rendered.indexOf(text);
    assert.ok(pos > last);
    last = pos;
  }
  for (const [user, ai] of texts) {
    const right = await chat.getByText(user, { exact: true }).boundingBox();
    const left = await chat.getByText(ai, { exact: true }).boundingBox();
    assert.ok(right && left && right.x > left.x && right.y < left.y);
    await chat.getByRole('button', { name: user, exact: true }).click();
    await page.getByRole('dialog').getByText(user, { exact: true }).waitFor();
    await page.getByRole('dialog').getByText('닫기', { exact: true }).click();
  }
  assert.equal(
    await page.getByRole('textbox', { name: '메시지 입력' }).count(),
    0,
  );
  assert.equal(
    await chat.getByText('안녕하세요. 오늘 하루는 어땠어요?').count(),
    0,
  );
  await button('뒤로').last().click();
  await button('새 대화 시작').waitFor();
});
