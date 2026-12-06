import assert from 'node:assert/strict';
import test from 'node:test';
import { requestModelDownloadSource } from '../src/settings/modelDownloads.ts';
import {
  AccountSessions,
  createAuthClient,
  authOrigin,
  AuthError,
} from '../src/auth/authClient.ts';

const origin = 'https://account.example.test',
  ai = 'https://ai.example.test';
const user = { id: 'account_demo', email: 'name@example.test' };
const response = (n) => ({
  user,
  access_token: 'access-token-synthetic-' + n,
  refresh_token: 'refresh-token-synthetic-' + n,
  token_type: 'Bearer',
  expires_in: 60,
});
function setup() {
  let persisted = null,
    current = null,
    version = 0;
  const calls = [];
  const api = createAuthClient(origin, async (url, options) => {
    const body = JSON.parse(options.body);
    calls.push([url, body]);
    if (url.endsWith('/logout')) return new Response(null, { status: 204 });
    if (
      url.endsWith('/refresh') &&
      body.refresh_token !== response(version).refresh_token
    )
      return Response.json({ error: 'unauthorized' }, { status: 401 });
    return Response.json(response(++version));
  });
  const vault = {
    read: async () => persisted,
    write: async (value) => {
      persisted = value;
    },
    clear: async () => {
      persisted = null;
    },
  };
  const manager = () =>
    new AccountSessions(origin, ai, api, vault, (id) => {
      current = id;
    });
  return { manager, calls, saved: () => persisted, id: () => current };
}
test('register, restore with a rotated refresh token, logout and account isolation', async () => {
  const env = setup(),
    first = env.manager();
  await first.signIn('register', ' name@example.test ', 'password-test');
  assert.deepEqual(env.calls[0], [
    origin + '/api/auth/register',
    { email: user.email, password: 'password-test' },
  ]);
  const identity = env.id();
  assert.deepEqual(identity.user, user);
  assert.ok(env.saved().includes(response(1).refresh_token));
  assert.ok(!env.saved().includes(response(1).access_token));
  assert.ok(!env.saved().includes('password-test'));
  const reboot = env.manager();
  await reboot.restore();
  assert.deepEqual(env.calls[1], [
    origin + '/api/auth/refresh',
    { refresh_token: response(1).refresh_token },
  ]);
  const restored = env.id();
  await assert.rejects(
    reboot.authorized(identity, () =>
      assert.fail('old workspace called after restore'),
    ),
    /unauthorized/,
  );
  assert.equal(
    await reboot.authorized(restored, async (t) => t),
    response(2).access_token,
  );
  await reboot.signOut();
  assert.equal(env.saved(), null);
  assert.equal(env.id(), null);
  assert.deepEqual(env.calls.at(-1), [
    origin + '/api/auth/logout',
    { refresh_token: response(2).refresh_token },
  ]);
  await assert.rejects(
    reboot.authorized(restored, () =>
      assert.fail('signed-out account made a request'),
    ),
    /unauthorized/,
  );
});
test('simultaneous 401s rotate once and resend both requests with the new access token', async () => {
  const env = setup(),
    manager = env.manager();
  await manager.signIn('login', user.email, 'password-test');
  const call = (token) => {
    if (token === response(1).access_token) throw new Error('http_status_401');
    return Promise.resolve(token);
  };
  assert.deepEqual(
    await Promise.all([
      manager.authorized(env.id(), call),
      manager.authorized(env.id(), call),
    ]),
    [response(2).access_token, response(2).access_token],
  );
  assert.equal(env.calls.filter(([url]) => url.endsWith('/refresh')).length, 1);
});
test('invalid credentials are sanitized and origin is HTTPS or loopback', async () => {
  const api = createAuthClient(origin, async () =>
    Response.json({ error: 'invalid_credentials' }, { status: 401 }),
  );
  await assert.rejects(
    api.authenticate('login', user.email, 'wrong-pass'),
    (e) => e instanceof AuthError && e.code === 'invalid_credentials',
  );
  assert.throws(() => authOrigin('http://example.test'), /auth_server_missing/);
  assert.throws(
    () => authOrigin('https://user@example.test/path'),
    /auth_server_missing/,
  );
});

test('model ticket uses the signed-in account, refreshes on 401 and keeps the download on its own service', async () => {
  const env = setup();
  const manager = env.manager();
  await manager.signIn('login', user.email, 'password-test');
  const ticket = 'a'.repeat(43);
  const calls = [];
  const source = await manager.authorized(env.id(), (token) =>
    requestModelDownloadSource(
      origin,
      'generalization',
      token,
      async (url, init) => {
        calls.push(url);
        assert.equal(init.method, 'POST');
        assert.equal(init.redirect, 'error');
        assert.deepEqual(JSON.parse(init.body), { group: 'generalization' });
        assert.equal(
          init.headers.Authorization,
          'Bearer ' + response(calls.length).access_token,
        );
        if (calls.length === 1) return new Response(null, { status: 401 });
        return Response.json({ ticket });
      },
    ),
  );
  assert.deepEqual(
    calls,
    Array(2).fill(origin + '/api/device-models/v1/tickets'),
  );
  assert.equal(source, origin + '/api/device-models/t/' + ticket);
  assert.ok(!env.saved().includes(ticket));
  for (const invalid of ['https://different.example/asset', '../private', '']) {
    await assert.rejects(
      requestModelDownloadSource(
        origin,
        'identity',
        response(2).access_token,
        async () => Response.json({ ticket: invalid }),
      ),
      /model_download_source/,
    );
  }
  await assert.rejects(
    requestModelDownloadSource(
      origin,
      'identity',
      response(2).access_token,
      async () => new Response(null, { status: 403 }),
    ),
    /model_download_forbidden/,
  );
});
