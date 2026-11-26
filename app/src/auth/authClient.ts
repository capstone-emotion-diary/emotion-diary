export type AccountUser = { id: string; email: string };
export type AccountCredential = { server: string; token: string };

const apiErrors = [
  'invalid_credentials_input',
  'email_already_registered',
  'invalid_credentials',
  'unauthorized',
  'auth_unavailable',
] as const;

type AuthErrorCode =
  | (typeof apiErrors)[number]
  | 'auth_server_missing'
  | 'auth_response_invalid'
  | 'auth_storage_unavailable'
  | 'auth_busy';

export class AuthError extends Error {
  readonly code: AuthErrorCode;

  constructor(code: AuthErrorCode) {
    super(code);
    this.code = code;
  }
}

export function authErrorText(cause: unknown): string {
  const code = cause instanceof AuthError ? cause.code : undefined;
  switch (code) {
    case 'invalid_credentials_input':
      return '이메일과 비밀번호 형식을 확인해 주세요.';
    case 'email_already_registered':
      return '이미 가입된 이메일이에요. 로그인해 주세요.';
    case 'invalid_credentials':
    case 'unauthorized':
      return '이메일이나 비밀번호를 다시 확인해 주세요.';
    case 'auth_server_missing':
      return '계정에 연결할 서버 주소를 확인해 주세요.';
    case 'auth_storage_unavailable':
      return '이 기기에 로그인 정보를 안전하게 저장할 수 없어요.';
    case 'auth_busy':
      return '계정 요청이 진행 중이에요. 잠시 기다려 주세요.';
    default:
      return '계정 서버에 연결하지 못했어요. 잠시 뒤 다시 시도해 주세요.';
  }
}

export function authOrigin(server: string) {
  let url: URL;
  try {
    url = new URL(server.trim());
  } catch {
    throw new AuthError('auth_server_missing');
  }
  if (
    url.pathname !== '/' ||
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    (url.protocol !== 'https:' &&
      !(
        url.protocol === 'http:' &&
        ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)
      ))
  ) {
    throw new AuthError('auth_server_missing');
  }
  return url.origin;
}

function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw new AuthError('auth_response_invalid');
  return value as Record<string, unknown>;
}

function accountUser(value: unknown): AccountUser {
  const { id, email } = object(value);
  if (
    typeof id !== 'string' ||
    !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/.test(id) ||
    Object.hasOwn(Object.prototype, id) ||
    typeof email !== 'string' ||
    !email.includes('@') ||
    email.length > 254
  )
    throw new AuthError('auth_response_invalid');
  return { id, email };
}

export function accountToken(value: unknown): string {
  if (typeof value !== 'string' || !/^[A-Za-z0-9._~-]{16,512}$/.test(value))
    throw new AuthError('auth_response_invalid');
  return value;
}

type AuthFetch = (
  url: string,
  request: {
    method: 'GET' | 'POST';
    redirect: 'error';
    credentials: 'omit';
    signal: AbortSignal;
    headers: Record<string, string>;
    body?: string;
  },
) => Promise<Pick<Response, 'ok' | 'status' | 'redirected' | 'text'>>;

export function createAuthClient(server: string, send: AuthFetch = fetch) {
  const origin = authOrigin(server);

  async function request(
    path: 'signup' | 'login' | 'me' | 'logout',
    credentials?: { email: string; password: string },
    token?: string,
  ) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await send(`${origin}/v1/auth/${path}`, {
        method: path === 'me' ? 'GET' : 'POST',
        redirect: 'error',
        credentials: 'omit',
        signal: controller.signal,
        headers: {
          Accept: 'application/json',
          ...(credentials && { 'Content-Type': 'application/json' }),
          ...(token && { Authorization: `Bearer ${accountToken(token)}` }),
        },
        ...(credentials && { body: JSON.stringify(credentials) }),
      });
      if (response.redirected) throw new AuthError('auth_unavailable');
      if (response.status === 204 && path === 'logout') return {};
      const body = await response.text();
      if (body.length > 8192) throw new AuthError('auth_response_invalid');
      let data: Record<string, unknown>;
      try {
        data = object(JSON.parse(body));
      } catch {
        if (response.ok) throw new AuthError('auth_response_invalid');
        data = {};
      }
      if (!response.ok) {
        const known = apiErrors.find((code) => code === data.error);
        if (known) throw new AuthError(known);
        if (response.status === 401)
          throw new AuthError(
            path === 'login' ? 'invalid_credentials' : 'unauthorized',
          );
        throw new AuthError('auth_unavailable');
      }
      if (path === 'logout') throw new AuthError('auth_response_invalid');
      return data;
    } catch (cause) {
      if (cause instanceof AuthError) throw cause;
      throw new AuthError('auth_unavailable');
    } finally {
      clearTimeout(timeout);
    }
  }

  return {
    async authenticate(
      path: 'signup' | 'login',
      email: string,
      password: string,
    ) {
      const data = await request(path, { email: email.trim(), password });
      return { user: accountUser(data.user), token: accountToken(data.token) };
    },
    async me(token: string) {
      return accountUser((await request('me', undefined, token)).user);
    },
    async logout(token: string) {
      await request('logout', undefined, token);
    },
  };
}
