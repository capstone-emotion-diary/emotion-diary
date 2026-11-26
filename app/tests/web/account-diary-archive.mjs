import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import test from 'node:test';

import { chromium } from 'playwright';

const web = process.env.EMOTION_DIARY_WEB_URL;
const api = process.env.EMOTION_DIARY_API_URL;
const password = 'synthetic-browser-password';

// Run against a disposable API with any responder and the Web bundle pointed at it.
test(
  'signed-in browser retrieves and deletes only its own confirmed diaries',
  { skip: !web || !api, timeout: 90000 },
  async (t) => {
    const browser = await chromium.launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      viewport: { width: 420, height: 850 },
      timezoneId: 'UTC',
    });
    await page.goto(web);
    const button = (name) => page.getByRole('button', { name, exact: true });
    const tab = (name) => page.getByRole('tab', { name, exact: true });
    const text = (value) => page.getByText(value, { exact: true });
    const id = randomUUID();
    const firstEmail = 'archive-a-' + id + '@example.test';
    const secondEmail = 'archive-b-' + id + '@example.test';

    function browserRequest(method, path) {
      const target = new URL(path, api).href;
      return page.waitForResponse(
        (response) =>
          response.url() === target && response.request().method() === method,
      );
    }

    async function request(method, path, token, body) {
      return fetch(new URL(path, api), {
        method,
        headers: {
          Authorization: 'Bearer ' + token,
          ...(body && { 'Content-Type': 'application/json' }),
        },
        ...(body && { body: JSON.stringify(body) }),
      });
    }

    async function checked(method, path, token, body) {
      const response = await request(method, path, token, body);
      assert.ok(response.ok, method + ' ' + path + ' -> ' + response.status);
      return response.json();
    }

    async function authenticate(mode, email) {
      const signingUp = mode === 'signup';
      if (signingUp) await button('가입하기').click();
      await page
        .getByRole('textbox', { name: '이메일', exact: true })
        .fill(email);
      await page
        .getByPlaceholder(signingUp ? '비밀번호 8자 이상' : '비밀번호 입력')
        .fill(password);
      const response = browserRequest('POST', '/v1/auth/' + mode);
      await button(signingUp ? '회원가입' : '로그인').click();
      const authenticated = await response;
      assert.equal(authenticated.status(), 200);
      const result = await authenticated.json();
      assert.equal(result.user.email, email);
      await tab('일기').waitFor();
      return result;
    }

    async function logout(account) {
      await button('설정').click();
      await text('로그인·계정').click();
      await text(account.user.email).waitFor();
      const response = browserRequest('POST', '/v1/auth/logout');
      await button('로그아웃').click();
      assert.equal((await response).status(), 204);
      await button('로그인').waitFor();
      const revoked = await request('GET', '/v1/diaries', account.token);
      assert.equal(revoked.status, 401);
    }

    async function seedDiary(token, body) {
      const conversation = await checked('POST', '/v1/conversations', token, {
        request_id: randomUUID(),
        registry_id: 'synthetic-browser-fixture',
      });
      const session = '/v1/conversations/' + conversation.session_id;
      const turn = randomUUID();
      await checked('POST', session + '/turns', token, {
        expected_revision: 0,
        message: {
          schema_version: '2.0',
          policy_version: 'pii-v4',
          request_id: turn,
          masked_text: body,
          entity_refs: [{ type: 'EMAIL', token: '[EMAIL_001]' }],
          active_types: ['PERSON', 'ORGANIZATION', 'PHONE', 'EMAIL'],
        },
      });
      const draft = await checked('POST', session + '/diary-draft', token, {
        request_id: randomUUID(),
        expected_revision: 1,
      });
      const entry = await checked(
        'POST',
        session + '/diary-draft/confirm',
        token,
        {
          request_id: randomUUID(),
          draft_id: draft.draft_id,
          expected_draft_revision: draft.draft_revision,
          confirmed: true,
          reviewed_source_ids: [turn],
        },
      );
      await checked('POST', session + '/close', token, {
        request_id: randomUUID(),
        expected_revision: 1,
      });
      return '/v1/diaries/' + entry.entry_id;
    }

    async function openDiaryList() {
      await tab('대화').click();
      const response = browserRequest('GET', '/v1/diaries');
      await tab('일기').click();
      assert.equal((await response).status(), 200);
    }

    async function openEntry(path, body) {
      const response = browserRequest('GET', path);
      await text(body).click();
      assert.equal((await response).status(), 200);
      await text('서버에 저장된 가림 상태의 일기예요.').waitFor();
      await text(body).last().waitFor();
      assert.equal(await button('일기 수정').count(), 0);
    }

    await button('건너뛰기').click();
    const first = await authenticate('signup', firstEmail);
    const firstBody = '첫 번째 기록의 가린 연락처는 [EMAIL_001]이다.';
    const nextBody = '다른 일기의 가린 연락처도 [EMAIL_001]이다.';
    const secondBody = '별도 계정 기록의 가린 연락처는 [EMAIL_001]이다.';
    const firstPath = await seedDiary(first.token, firstBody);
    await seedDiary(first.token, nextBody);
    await openDiaryList();
    await text(firstBody).waitFor();
    await text(nextBody).waitFor();
    await tab('달력').click();
    await text(firstBody).waitFor();
    await text(nextBody).waitFor();
    await openEntry(firstPath, firstBody);
    await button('뒤로').click();
    await logout(first);

    const second = await authenticate('signup', secondEmail);
    assert.notEqual(first.user.id, second.user.id);
    await seedDiary(second.token, secondBody);
    await openDiaryList();
    await text(secondBody).waitFor();
    assert.equal(await text(firstBody).count(), 0);
    assert.equal(await text(nextBody).count(), 0);
    const foreign = await request('GET', firstPath, second.token);
    assert.equal(foreign.status, 404);
    const foreignDelete = await request('DELETE', firstPath, second.token, {
      request_id: randomUUID(),
      expected_revision: 1,
    });
    assert.equal(foreignDelete.status, 404);
    await logout(second);

    const reentered = await authenticate('login', firstEmail);
    assert.equal(reentered.user.id, first.user.id);
    await text(firstBody).waitFor();
    await text(nextBody).waitFor();
    assert.equal(await text(secondBody).count(), 0);
    await openEntry(firstPath, firstBody);
    await button('일기 삭제').click();
    await text('이 일기를 삭제할까요?').waitFor();
    const removed = browserRequest('DELETE', firstPath);
    await button('삭제하기').click();
    assert.equal((await removed).status(), 200);
    await text(nextBody).waitFor();
    await text(firstBody).waitFor({ state: 'hidden' });
    assert.equal(
      (await request('GET', firstPath, reentered.token)).status,
      404,
    );
    await logout(reentered);
  },
);
