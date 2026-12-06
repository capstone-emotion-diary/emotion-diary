import { requireOptionalNativeModule } from 'expo';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { AppState, Platform } from 'react-native';
import { useAuth } from '../auth/AuthContext';
import {
  modelGroups,
  requiredModel,
  type ModelDownloads,
  type ModelGroup,
} from './modelDownloads';

type NativeDownloads = {
  getModelDownloads(): Promise<ModelDownloads>;
  downloadModelGroup(group: ModelGroup, baseUrl: string): Promise<void>;
};
const native =
  Platform.OS === 'android'
    ? requireOptionalNativeModule<NativeDownloads>('LocalIdentity')
    : null;

type Library = {
  models?: ModelDownloads;
  readFailed: boolean;
  available: boolean;
  hasSource: boolean;
  starting: readonly ModelGroup[];
  failures: Partial<Record<ModelGroup, string>>;
  refresh(): Promise<void>;
  download(group: ModelGroup): Promise<void>;
};
const LibraryContext = createContext<Library | null>(null);

export function ModelDownloadsProvider({ children }: { children: ReactNode }) {
  const { serviceServer, modelDownloadSource } = useAuth();
  const available = !!native?.getModelDownloads && !!native.downloadModelGroup;
  const [models, setModels] = useState<ModelDownloads>();
  const [readFailed, setReadFailed] = useState(false);
  const [failures, setFailures] = useState<Library['failures']>({});
  const running = useRef(new Set<ModelGroup>());
  const [starting, setStarting] = useState<ModelGroup[]>([]);
  const request = useRef(0);
  const mounted = useRef(false);
  const refresh = useCallback(async () => {
    if (!available || !native) return;
    const revision = ++request.current;
    try {
      const next = await native.getModelDownloads();
      if (!mounted.current || revision !== request.current) return;
      setModels(next);
      setReadFailed(false);
    } catch {
      if (!mounted.current || revision !== request.current) return;
      setModels(undefined);
      setReadFailed(true);
    }
  }, [available]);
  useEffect(() => {
    if (!available) return;
    mounted.current = true;
    void Promise.resolve().then(refresh);
    const subscription = AppState.addEventListener('change', (state) => {
      if (state === 'active') void refresh();
    });
    return () => {
      mounted.current = false;
      subscription.remove();
    };
  }, [available, refresh]);
  const transferring =
    starting.length > 0 ||
    modelGroups.some((group) => models?.[group].status === 'downloading');
  useEffect(() => {
    if (!transferring) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const schedule = () => {
      timer = setTimeout(async () => {
        await refresh();
        if (active) schedule();
      }, 750);
    };
    schedule();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [refresh, transferring]);

  async function download(group: ModelGroup) {
    if (!available || !native || !serviceServer || running.current.has(group))
      return;
    running.current.add(group);
    setStarting([...running.current]);
    setFailures((previous) => ({ ...previous, [group]: undefined }));
    try {
      const source = await modelDownloadSource(group);
      await native.downloadModelGroup(group, source);
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : '';
      let error = 'network';
      if (message === 'http_status_401' || message === 'unauthorized')
        error = 'unauthorized';
      else if (message === 'model_download_forbidden') error = 'forbidden';
      else if (message === 'model_download_source') error = 'source';
      setFailures((previous) => ({ ...previous, [group]: error }));
    } finally {
      await refresh();
      running.current.delete(group);
      setStarting([...running.current]);
    }
  }

  return (
    <LibraryContext.Provider
      value={{
        models,
        available,
        hasSource: !!serviceServer,
        readFailed,
        starting,
        failures,
        refresh,
        download,
      }}
    >
      {children}
    </LibraryContext.Provider>
  );
}

export function useModelDownloads() {
  const library = useContext(LibraryContext);
  if (!library) throw new Error('ModelDownloadsProvider_missing');
  return library;
}

export function useRequiredModel(...groups: ModelGroup[]) {
  const { models } = useModelDownloads();
  return Platform.OS === 'android'
    ? requiredModel(models, ...groups)
    : undefined;
}
