export type AccountUser = { id: string; email: string };

const apiErrors = [
  'demo_finished',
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
    case 'demo_finished':
      return '시연 기간이 끝났어요.';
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
  if (typeof value !== 'string' || !/^[A-Za-z0-9._~-]{16,8192}$/.test(value))
    throw new AuthError('auth_response_invalid');
  return value;
}

type AuthFetch = (
  url: string,
  init: RequestInit,
) => Promise<Pick<Response, 'ok' | 'status' | 'redirected' | 'text'>>;
export type AccountGrant = {
  user: AccountUser;
  access: string;
  refresh: string;
  expiresAt: number;
};
export type AccountIdentity = {
  kind: 'account';
  serviceServer: string;
  server: string;
  user: AccountUser;
};
export type CredentialVault = {
  read(): Promise<string | null>;
  write(value: string): Promise<void>;
  clear(): Promise<void>;
};

// A temporary public demo address may be reassigned after the server shuts down.
function requireActiveDemo() {
  const deadline = process.env.EXPO_PUBLIC_DEMO_END_UTC;
  if (deadline && !(Date.now() < Date.parse(deadline))) {
    throw new AuthError('demo_finished');
  }
}

export function createAuthClient(server: string, send: AuthFetch = fetch) {
  const origin = authOrigin(server);
  async function request(path: string, input: object) {
    requireActiveDemo();
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await send(origin + '/api/auth/' + path, {
        method: 'POST',
        redirect: 'error',
        credentials: 'omit',
        signal: controller.signal,
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(input),
      });
      if (response.redirected) throw new AuthError('auth_unavailable');
      if (path === 'logout' && response.status === 204) return {};
      const raw = await response.text();
      if (raw.length > 16384) throw new AuthError('auth_response_invalid');
      let data: Record<string, unknown> = {};
      if (raw) {
        try {
          data = object(JSON.parse(raw));
        } catch {
          if (response.ok) throw new AuthError('auth_response_invalid');
        }
      }
      if (!response.ok) {
        const known = apiErrors.find((code) => code === data.error);
        throw new AuthError(
          known ??
            (response.status === 401 ? 'unauthorized' : 'auth_unavailable'),
        );
      }
      return data;
    } catch (error) {
      if (error instanceof AuthError) throw error;
      throw new AuthError('auth_unavailable');
    } finally {
      clearTimeout(timeout);
    }
  }

  function grant(data: Record<string, unknown>): AccountGrant {
    if (
      data.token_type !== 'Bearer' ||
      typeof data.expires_in !== 'number' ||
      !Number.isSafeInteger(data.expires_in) ||
      data.expires_in <= 0
    )
      throw new AuthError('auth_response_invalid');
    return {
      user: accountUser(data.user),
      access: accountToken(data.access_token),
      refresh: accountToken(data.refresh_token),
      expiresAt: Date.now() + data.expires_in * 1000,
    };
  }
  return {
    async authenticate(
      mode: 'login' | 'register',
      email: string,
      password: string,
    ) {
      return grant(await request(mode, { email: email.trim(), password }));
    },
    async refresh(refreshToken: string) {
      return grant(
        await request('refresh', { refresh_token: accountToken(refreshToken) }),
      );
    },
    async logout(refreshToken: string) {
      await request('logout', { refresh_token: accountToken(refreshToken) });
    },
  };
}

export class AccountSessions {
  private grant?: AccountGrant;
  private identity?: AccountIdentity;
  private queue: Promise<unknown> = Promise.resolve();
  readonly serviceServer: string;
  readonly server: string;
  private api: ReturnType<typeof createAuthClient>;
  private vault: CredentialVault;
  private publish: (identity: AccountIdentity | null) => void;
  constructor(
    serviceServer: string,
    server: string,
    api: ReturnType<typeof createAuthClient>,
    vault: CredentialVault,
    publish: (identity: AccountIdentity | null) => void,
  ) {
    this.serviceServer = serviceServer;
    this.server = server;
    this.api = api;
    this.vault = vault;
    this.publish = publish;
  }
  private serial<T>(task: () => Promise<T>) {
    const next = this.queue.then(task);
    this.queue = next.catch(() => undefined);
    return next;
  }
  private async clear() {
    this.identity = undefined;
    this.grant = undefined;
    this.publish(null);
    await this.vault.clear();
  }
  private async accept(next: AccountGrant) {
    try {
      await this.vault.write(
        JSON.stringify({
          origin: this.serviceServer,
          aiOrigin: this.server,
          userId: next.user.id,
          refresh: next.refresh,
        }),
      );
    } catch {
      await this.api.logout(next.refresh).catch(() => undefined);
      await this.clear().catch(() => undefined);
      throw new AuthError('auth_storage_unavailable');
    }
    this.grant = next;
    if (!this.identity) {
      this.identity = {
        kind: 'account',
        serviceServer: this.serviceServer,
        server: this.server,
        user: next.user,
      };
      this.publish(this.identity);
    }
    return next;
  }
  private async rotate(refresh: string, owner: string) {
    try {
      const next = await this.api.refresh(refresh);
      if (next.user.id !== owner) {
        await this.api.logout(next.refresh).catch(() => undefined);
        await this.clear();
        throw new AuthError('auth_response_invalid');
      }
      return await this.accept(next);
    } catch (cause) {
      if (cause instanceof AuthError && cause.code === 'unauthorized')
        await this.clear();
      throw cause;
    }
  }
  restore() {
    return this.serial(async () => {
      const raw = await this.vault.read();
      if (!raw) return;
      let refresh: string, userId: string;
      try {
        const saved = object(JSON.parse(raw));
        if (
          saved.origin !== this.serviceServer ||
          saved.aiOrigin !== this.server ||
          typeof saved.userId !== 'string'
        )
          throw new AuthError('auth_response_invalid');
        userId = saved.userId;
        refresh = accountToken(saved.refresh);
      } catch {
        await this.vault.clear();
        return;
      }
      try {
        await this.rotate(refresh, userId);
      } catch (cause) {
        if (!(cause instanceof AuthError && cause.code === 'unauthorized'))
          throw cause;
      }
    });
  }
  signIn(mode: 'login' | 'register', email: string, password: string) {
    return this.serial(async () => {
      if (this.identity) throw new AuthError('auth_busy');
      await this.accept(await this.api.authenticate(mode, email, password));
    });
  }
  signOut() {
    return this.serial(async () => {
      const token = this.grant?.refresh;
      if (token) {
        try {
          await this.api.logout(token);
        } catch (cause) {
          if (!(cause instanceof AuthError && cause.code === 'unauthorized'))
            throw cause;
        }
      }
      await this.clear();
    });
  }
  async authorized<T>(
    identity: AccountIdentity,
    send: (token: string) => Promise<T>,
  ) {
    const get = (rejected?: string) =>
      this.serial(async () => {
        requireActiveDemo();
        if (!this.grant || this.identity !== identity)
          throw new AuthError('unauthorized');
        if (
          this.grant.expiresAt <= Date.now() + 5000 ||
          this.grant.access === rejected
        )
          return (await this.rotate(this.grant.refresh, identity.user.id))
            .access;
        return this.grant.access;
      });
    const access = await get();
    let result: T;
    try {
      result = await send(access);
    } catch (cause) {
      if (!(cause instanceof Error && cause.message === 'http_status_401'))
        throw cause;
      const renewed = await get(access);
      result = await send(renewed);
    }
    if (this.identity !== identity) throw new AuthError('unauthorized');
    return result;
  }
}
