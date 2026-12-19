import { SafetyPreferences } from './SafetyPreferences';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { requireOptionalNativeModule } from 'expo';
import { Platform } from 'react-native';
import { generalizationPreferences } from './generalizationPreferences';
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

// 개인정보가 아닌 화면 설정만 저장한다. 원문·이름·대응표는 넣지 않는다.
const STORAGE_KEY = 'emotion-diary/settings/v1';
const preferences = generalizationPreferences(AsyncStorage);

export type ReviewMode = 'always' | 'ambiguous';
export const REVIEW_MODE_LABELS: Record<ReviewMode, string> = {
  always: '항상 확인',
  ambiguous: '애매할 때만 확인',
};
const REVIEW_MODE_KEY = 'emotion-diary/review-mode/v1';

type SettingsValue = {
  reviewMode: ReviewMode | null;
  setReviewMode: (mode: ReviewMode) => Promise<void>;
  generalization: boolean | null;
  generalizationError?: string;
  setGeneralization: (enabled: boolean) => void;
  generalizationReady: boolean;
  reloadGeneralization: () => void;
};

const SettingsContext = createContext<SettingsValue | null>(null);

export function SettingsProvider({
  children,
  accountScope,
}: {
  children: ReactNode;
  accountScope?: string;
}) {
  const settingsKey = accountScope
    ? STORAGE_KEY + '/' + accountScope
    : STORAGE_KEY;
  const reviewKey = accountScope
    ? REVIEW_MODE_KEY + '/' + accountScope
    : REVIEW_MODE_KEY;
  const [reviewMode, setMode] = useState<ReviewMode | null>(null);
  useEffect(() => {
    let active = true;
    AsyncStorage.getItem(reviewKey)
      .then((saved) => {
        if (active)
          setMode(
            saved === null || saved === 'ambiguous' ? 'ambiguous' : 'always',
          );
      })
      .catch(() => {
        if (active) setMode('always');
      });
    return () => {
      active = false;
    };
  }, [reviewKey]);
  const setReviewMode = useCallback(
    async (mode: ReviewMode) => {
      await AsyncStorage.setItem(reviewKey, mode);
      setMode(mode);
    },
    [reviewKey],
  );

  const [generalizationSetting, setGeneralizationSetting] = useState<{
    key: string;
    enabled: boolean;
  }>();
  const [generalizationError, setGeneralizationError] = useState<string>();
  const generalization =
    generalizationSetting?.key === settingsKey
      ? generalizationSetting.enabled
      : null;
  const [pendingWrites, setPendingWrites] = useState(0);
  const generalizationReady = generalization !== null && pendingWrites === 0;
  useEffect(() => {
    if (Platform.OS !== 'android' || !generalization || !generalizationReady)
      return;
    const native = requireOptionalNativeModule<{
      preloadGeneralization?: () => Promise<void>;
    }>('LocalIdentity');
    // Sending retries an unavailable model through the normal review flow.
    void native?.preloadGeneralization?.().catch(() => {});
  }, [generalization, generalizationReady]);
  const [reload, setReload] = useState(0);
  const reloadGeneralization = useCallback(() => setReload((n) => n + 1), []);
  const activeScope = useRef<string | undefined>(undefined);

  useEffect(() => {
    let active = true;
    activeScope.current = settingsKey;
    preferences
      .load(settingsKey)
      .then((enabled) => {
        if (active) {
          setGeneralizationSetting({ key: settingsKey, enabled });
          setGeneralizationError(undefined);
        }
      })
      .catch(() => {
        if (active) {
          setGeneralizationSetting(undefined);
          setGeneralizationError(
            '‘민감한 말 돌려 말하기’ 설정을 읽지 못했어요. 설정을 다시 불러와 주세요.',
          );
        }
      });
    return () => {
      active = false;
      activeScope.current = undefined;
    };
  }, [settingsKey, reload]);

  const setGeneralization = useCallback(
    (enabled: boolean) => {
      setPendingWrites((n) => n + 1);
      void preferences
        .save(settingsKey, enabled)
        .then(() => {
          if (activeScope.current === settingsKey) {
            setGeneralizationSetting({ key: settingsKey, enabled });
            setGeneralizationError(undefined);
          }
        })
        .catch(() => {
          if (activeScope.current === settingsKey)
            setGeneralizationError(
              '‘민감한 말 돌려 말하기’ 설정을 저장하지 못했어요. 다시 시도해 주세요.',
            );
        })
        .finally(() => setPendingWrites((n) => n - 1));
    },
    [settingsKey],
  );

  const value = useMemo(
    () => ({
      generalizationReady,
      generalization,
      generalizationError,
      setGeneralization,
      reloadGeneralization,
      reviewMode,
      setReviewMode,
    }),
    [
      generalizationReady,
      generalization,
      generalizationError,
      setGeneralization,
      reloadGeneralization,
      reviewMode,
      setReviewMode,
    ],
  );
  return (
    <SettingsContext.Provider value={value}>
      <SafetyPreferences key={accountScope} accountScope={accountScope}>
        {children}
      </SafetyPreferences>
    </SettingsContext.Provider>
  );
}

export function useSettings(): SettingsValue {
  const value = useContext(SettingsContext);
  if (!value) throw new Error('SettingsProvider_missing');
  return value;
}
