import assert from 'node:assert/strict';

export async function mockAccountLogin(page) {
  await page.route('**/api/auth/login', async (route) => {
    const request = route.request();
    const headers = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Headers': 'content-type',
      'Access-Control-Allow-Methods': 'POST, OPTIONS',
    };
    if (request.method() === 'OPTIONS')
      return route.fulfill({ status: 204, headers });
    assert.equal(request.method(), 'POST');
    assert.deepEqual(request.postDataJSON(), {
      email: 'example@example.test',
      password: 'local-test',
    });
    return route.fulfill({
      status: 200,
      headers,
      json: {
        user: { id: 'account_demo', email: 'example@example.test' },
        access_token: 'access-token-local-ui-test',
        refresh_token: 'refresh-token-local-ui-test',
        token_type: 'Bearer',
        expires_in: 600,
      },
    });
  });
}
