import { fetch as streamFetch } from 'expo/fetch';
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
import {
  requestModelDownloadSource,
  type ModelGroup,
} from '../settings/modelDownloads';
import * as SecureStore from 'expo-secure-store';
import { conversationTransport } from '../../modules/local-identity/conversation';
import type {
  BackgroundConversation,
  ConversationTransport,
} from '../../modules/local-identity';
import {
  accountConversation,
  getDeviceConfig,
  demoConversation,
} from '../conversation/runtime';
import {
  AccountSessions,
  authOrigin,
  AuthError,
  createAuthClient,
  type AccountIdentity,
  type CredentialVault,
} from './authClient';

export type AuthSession = AccountIdentity | { kind: 'demo' };
type AuthValue = {
  ready: boolean;
  session: AuthSession | null;
  serverConfigured: boolean;
  serviceServer?: string;
  restoreFailed: boolean;
  signIn(email: string, password: string): Promise<void>;
  signUp(email: string, password: string): Promise<void>;
  signOut(): Promise<void>;
  enterDemo(): void;
  openConversation(): Promise<BackgroundConversation>;
  requestAI: ConversationTransport;
  modelDownloadSource(group: ModelGroup): Promise<string>;
};
const AuthContext = createContext<AuthValue | null>(null);
const key = 'emotion-diary.account.refresh.v1';
const options = {
  keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
};
// Browser previews keep credentials in memory for the current page. Mobile refresh tokens are stored by the OS.
const vault: CredentialVault = {
  read: () =>
    Platform.OS === 'web'
      ? Promise.resolve(null)
      : SecureStore.getItemAsync(key, options),
  write: (value) =>
    Platform.OS === 'web'
      ? Promise.resolve()
      : SecureStore.setItemAsync(key, value, options),
  clear: () =>
    Platform.OS === 'web'
      ? Promise.resolve()
      : SecureStore.deleteItemAsync(key, options),
};

async function configuredServers() {
  const provisioned =
    Platform.OS === 'android'
      ? await getDeviceConfig().catch(() => undefined)
      : undefined;
  const service =
    process.env.EXPO_PUBLIC_API_URL?.trim() ||
    provisioned?.service_server ||
    (__DEV__ ? 'http://127.0.0.1:8080' : undefined);
  const ai =
    process.env.EXPO_PUBLIC_AI_URL?.trim() ||
    provisioned?.server ||
    (__DEV__ ? 'http://127.0.0.1:8000' : undefined);
  return service && ai
    ? { service: authOrigin(service), ai: authOrigin(ai) }
    : null;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<AuthSession | null>(null);
  const [ready, setReady] = useState(false);
  const [restoreFailed, setRestoreFailed] = useState(false);
  const [manager, setManager] = useState<AccountSessions | null>(null);
  const initialization = useRef<Promise<void> | null>(null);
  useEffect(() => {
    let active = true;
    initialization.current ??= (async () => {
      const config = await configuredServers();
      if (!config) return;
      const account = new AccountSessions(
        config.service,
        config.ai,
        createAuthClient(config.service),
        vault,
        setSession,
      );
      setManager(account);
      await account.restore();
    })();
    void initialization.current
      .catch(() => {
        if (active) setRestoreFailed(true);
      })
      .finally(() => {
        if (active) setReady(true);
      });
    return () => {
      active = false;
    };
  }, []);
  const authenticate = useCallback(
    async (mode: 'login' | 'register', email: string, password: string) => {
      if (!ready || session) throw new AuthError('auth_busy');
      if (!manager) throw new AuthError('auth_server_missing');
      await manager.signIn(mode, email, password);
      setRestoreFailed(false);
    },
    [ready, session, manager],
  );
  const requestAI = useCallback<ConversationTransport>(
    async (method, path, body, preview) => {
      if (session?.kind !== 'account' || !manager)
        throw new AuthError('unauthorized');
      if (!path.startsWith('/v1/'))
        throw new Error('invalid_conversation_path');
      // The recording gateway shares the account origin with its existing diary archive.
      const route =
        process.env.EXPO_PUBLIC_AI_ROUTE === 'bedrock'
          ? '/bedrock' + path
          : path;
      return manager.authorized(session, (token) =>
        conversationTransport(session.server, token, streamFetch)(
          method,
          route,
          body,
          preview,
        ),
      );
    },
    [session, manager],
  );
  const client = useMemo(() => {
    let pending: Promise<BackgroundConversation> | undefined;
    return () => {
      if (!session) return Promise.reject(new AuthError('unauthorized'));
      pending ??= (
        session.kind === 'demo'
          ? demoConversation()
          : accountConversation(session.server, session.user.id, requestAI)
      ).catch((error) => {
        pending = undefined;
        throw error;
      });
      return pending;
    };
  }, [session, requestAI]);
  const modelDownloadSource = useCallback(
    async (group: ModelGroup) => {
      if (!manager) throw new AuthError('auth_server_missing');
      if (process.env.EXPO_PUBLIC_MODEL_TICKETS !== '1')
        return manager.serviceServer + '/api/device-models/v1';
      if (session?.kind !== 'account') throw new AuthError('unauthorized');
      return manager.authorized(session, (token) =>
        requestModelDownloadSource(session.serviceServer, group, token),
      );
    },
    [manager, session],
  );
  const value = useMemo<AuthValue>(
    () => ({
      ready,
      session,
      restoreFailed,
      serverConfigured: manager !== null,
      serviceServer: manager?.serviceServer,
      signIn: (email, password) => authenticate('login', email, password),
      signUp: (email, password) => authenticate('register', email, password),
      signOut: async () => {
        if (session?.kind === 'account') await manager?.signOut();
        else setSession(null);
      },
      enterDemo: () => {
        if (ready && !session && __DEV__) setSession({ kind: 'demo' });
      },
      openConversation: client,
      requestAI,
      modelDownloadSource,
    }),
    [
      ready,
      session,
      restoreFailed,
      authenticate,
      client,
      requestAI,
      manager,
      modelDownloadSource,
    ],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error('AuthProvider_missing');
  return auth;
}
