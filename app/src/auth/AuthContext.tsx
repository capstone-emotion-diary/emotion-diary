import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { Platform } from 'react-native';
import { fetch as fetchAccount } from 'expo/fetch';
import * as SecureStore from 'expo-secure-store';

import {
  deviceConversationOrigin,
  openDeviceConversation,
  resetDeviceConversation,
} from '../../modules/local-identity';
import type { BackgroundConversation } from '../../modules/local-identity';
import {
  accountToken,
  authOrigin,
  createAuthClient,
  AuthError,
  type AccountCredential,
  type AccountUser,
} from './authClient';

type AccountSession = AccountCredential & {
  kind: 'account';
  user: AccountUser;
};

export type AuthSession = AccountSession | { kind: 'demo' };

type AuthValue = {
  ready: boolean;
  session: AuthSession | null;
  serverConfigured: boolean;
  restoreFailed: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  enterDemo: () => void;
  openConversation: () => Promise<BackgroundConversation>;
};

const AuthContext = createContext<AuthValue | null>(null);
const STORAGE_KEY = 'emotion-diary.account.v1';
const secureOptions = {
  keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
};

function authClient(server: string) {
  return createAuthClient(server, fetchAccount);
}

async function configuredOrigin() {
  const override = process.env.EXPO_PUBLIC_API_URL;
  if (override?.trim()) return authOrigin(override);
  if (Platform.OS !== 'android') return null;
  const provisioned = await deviceConversationOrigin().catch(() => undefined);
  return typeof provisioned === 'string' ? authOrigin(provisioned) : null;
}

async function hasSecureStorage() {
  if (Platform.OS === 'web') return false;
  if (!(await SecureStore.isAvailableAsync().catch(() => false)))
    throw new AuthError('auth_storage_unavailable');
  return true;
}

async function removeStoredSession() {
  if (await hasSecureStorage())
    await SecureStore.deleteItemAsync(STORAGE_KEY, secureOptions);
}

async function readStoredSession(): Promise<AccountCredential | null> {
  if (!(await hasSecureStorage())) return null;
  const raw = await SecureStore.getItemAsync(STORAGE_KEY, secureOptions);
  if (raw === null) return null;
  try {
    const credential = JSON.parse(raw) as Partial<AccountCredential>;
    if (typeof credential.server !== 'string')
      throw new AuthError('auth_response_invalid');
    return {
      server: authOrigin(credential.server),
      token: accountToken(credential.token),
    };
  } catch {
    await removeStoredSession();
    return null;
  }
}

function unauthorized(cause: unknown) {
  return cause instanceof AuthError && cause.code === 'unauthorized';
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [server, setServer] = useState<string | null>(null);
  const [session, setSession] = useState<AuthSession | null>(null);
  const [restoreFailed, setRestoreFailed] = useState(false);
  const current = useRef<AuthSession | null>(null);
  const queue = useRef<Promise<unknown>>(Promise.resolve());

  const changeSession = useCallback((next: AuthSession | null) => {
    resetDeviceConversation();
    current.current = next;
    setSession(next);
  }, []);

  const enqueue = useCallback(function run<Result>(
    task: () => Promise<Result>,
  ) {
    const next = queue.current.then(task);
    queue.current = next.catch(() => {});
    return next;
  }, []);

  useEffect(() => {
    let active = true;
    async function restore() {
      const origin = await configuredOrigin();
      if (!active) return;
      setServer(origin);
      if (!origin) return;
      const credential = await readStoredSession();
      if (!credential || !active) return;
      if (credential.server !== origin) {
        await removeStoredSession();
        return;
      }
      try {
        const user = await authClient(origin).me(credential.token);
        if (active) changeSession({ kind: 'account', user, ...credential });
      } catch (cause) {
        if (!active) return;
        if (unauthorized(cause)) await removeStoredSession();
        else throw cause;
      }
    }
    void restore()
      .catch(() => {
        if (active) setRestoreFailed(true);
      })
      .finally(() => {
        if (active) setReady(true);
      });
    return () => {
      active = false;
    };
  }, [changeSession]);

  const authenticate = useCallback(
    (mode: 'login' | 'signup', email: string, password: string) =>
      enqueue(async () => {
        if (!server) throw new AuthError('auth_server_missing');
        if (!ready || current.current) throw new AuthError('auth_busy');
        const persistent = await hasSecureStorage();
        const client = authClient(server);
        const { user, token } = await client.authenticate(
          mode,
          email,
          password,
        );
        if (persistent) {
          try {
            await SecureStore.setItemAsync(
              STORAGE_KEY,
              JSON.stringify({ server, token }),
              secureOptions,
            );
          } catch {
            await client.logout(token).catch(() => {});
            throw new AuthError('auth_storage_unavailable');
          }
        }
        setRestoreFailed(false);
        changeSession({ kind: 'account', user, server, token });
      }),
    [changeSession, enqueue, ready, server],
  );

  const signIn = useCallback(
    (email: string, password: string) => authenticate('login', email, password),
    [authenticate],
  );
  const signUp = useCallback(
    (email: string, password: string) =>
      authenticate('signup', email, password),
    [authenticate],
  );

  const signOut = useCallback(
    () =>
      enqueue(async () => {
        const mounted = current.current;
        if (!mounted) return;
        if (mounted.kind === 'demo') {
          changeSession(null);
          return;
        }
        try {
          await authClient(mounted.server).logout(mounted.token);
        } catch (cause) {
          if (!unauthorized(cause)) throw cause;
        }
        // A revoked token cannot restore an account, even if OS storage is briefly locked.
        try {
          await removeStoredSession();
        } finally {
          changeSession(null);
        }
      }),
    [changeSession, enqueue],
  );

  const enterDemo = useCallback(() => {
    void enqueue(async () => {
      if (ready && !current.current) changeSession({ kind: 'demo' });
    });
  }, [changeSession, enqueue, ready]);

  const invalidateSession = useCallback(
    (expired: AccountSession) => {
      void enqueue(async () => {
        if (current.current !== expired) return;
        changeSession(null);
        await removeStoredSession();
      }).catch(() => setRestoreFailed(true));
    },
    [changeSession, enqueue],
  );

  const openConversation = useCallback(() => {
    if (!session) return Promise.reject(new AuthError('unauthorized'));
    if (session.kind === 'demo') return openDeviceConversation(session);
    return openDeviceConversation({
      kind: 'account',
      userId: session.user.id,
      server: session.server,
      token: session.token,
      onUnauthorized: () => invalidateSession(session),
    });
  }, [invalidateSession, session]);

  const value = useMemo(
    () => ({
      ready,
      session,
      serverConfigured: server !== null,
      restoreFailed,
      signIn,
      signUp,
      signOut,
      enterDemo,
      openConversation,
    }),
    [
      enterDemo,
      openConversation,
      ready,
      restoreFailed,
      server,
      session,
      signIn,
      signOut,
      signUp,
    ],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error('AuthProvider_missing');
  return value;
}
