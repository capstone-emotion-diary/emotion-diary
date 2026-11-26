import assert from 'node:assert/strict';
import test from 'node:test';

import { authOrigin, createAuthClient } from '../src/auth/authClient.ts';

const account = { id: 'account-demo', email: 'demo@example.test' };
const token = 'synthetic-account-token';
const server = 'https://diary.example.test';

test('signup, login, account check and logout use their scoped API requests', async () => {
  const calls = [];
  const client = createAuthClient(server, async (url, options) => {
    calls.push({ url, options });
    if (url.endsWith('/logout')) return new Response(null, { status: 204 });
    if (url.endsWith('/me')) return Response.json({ user: account });
    return Response.json({ user: account, token });
  });
  assert.deepEqual(
    await client.authenticate(
      'signup',
      '  demo@example.test  ',
      ' passphrase ',
    ),
    { user: account, token },
  );
  assert.deepEqual(
    await client.authenticate('login', account.email, ' passphrase '),
    { user: account, token },
  );
  assert.deepEqual(await client.me(token), account);
  await client.logout(token);
  assert.deepEqual(
    calls.map(({ url, options }) => [url, options.method, options.redirect]),
    [
      [server + '/v1/auth/signup', 'POST', 'error'],
      [server + '/v1/auth/login', 'POST', 'error'],
      [server + '/v1/auth/me', 'GET', 'error'],
      [server + '/v1/auth/logout', 'POST', 'error'],
    ],
  );
  assert.deepEqual(JSON.parse(calls[0].options.body), {
    email: account.email,
    password: ' passphrase ',
  });
  assert.equal(calls[1].options.headers.Authorization, undefined);
  assert.equal(calls[2].options.headers.Authorization, 'Bearer ' + token);
  assert.equal(calls[3].options.headers.Authorization, 'Bearer ' + token);
  assert.equal(calls[2].options.body, undefined);
});

test('account transport restricts origins and sanitizes server failures', async () => {
  assert.equal(authOrigin('http://127.0.0.1:8000/'), 'http://127.0.0.1:8000');
  for (const invalid of [
    'http://diary.example.test',
    'https://account:secret@diary.example.test/',
    'https://diary.example.test/v1',
  ]) {
    assert.throws(() => authOrigin(invalid), {
      message: 'auth_server_missing',
    });
  }
  const failed = createAuthClient(server, async () =>
    Response.json({ error: 'internal details' }, { status: 401 }),
  );
  await assert.rejects(
    failed.authenticate('login', account.email, 'password'),
    {
      message: 'invalid_credentials',
    },
  );
  await assert.rejects(failed.me(token), { message: 'unauthorized' });
  const duplicate = createAuthClient(server, async () =>
    Response.json({ error: 'email_already_registered' }, { status: 409 }),
  );
  await assert.rejects(
    duplicate.authenticate('signup', account.email, 'password'),
    { message: 'email_already_registered' },
  );
});

test('sign-in rejects a malformed token or account identity', async () => {
  for (const response of [
    { user: account, token: 'invalid token containing spaces' },
    { user: { ...account, id: 'constructor' }, token },
  ]) {
    const client = createAuthClient(server, async () =>
      Response.json(response),
    );
    await assert.rejects(
      client.authenticate('login', account.email, 'password'),
      {
        message: 'auth_response_invalid',
      },
    );
  }
});
