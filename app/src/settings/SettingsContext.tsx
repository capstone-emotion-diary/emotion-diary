import { SafetyPreferences } from './SafetyPreferences';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { sensitivePreferences } from './sensitivePreferences';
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

import {
  DEFAULT_SENSITIVE,
  STRICT_SENSITIVE,
  type SensitiveCategory,
  type SensitiveMode,
  type SensitiveSettings,
} from './sensitivePolicy';
export {
  DEFAULT_SENSITIVE,
  type SensitiveCategory,
  type SensitiveMode,
  type SensitiveSettings,
} from './sensitivePolicy';

// 개인정보가 아닌 화면 설정만 저장한다. 원문·이름·대응표는 넣지 않는다.
const STORAGE_KEY = 'emotion-diary/settings/v1';
const preferences = sensitivePreferences(AsyncStorage);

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
  sensitiveReady: boolean;
  sensitive: SensitiveSettings;
  sensitiveError?: string;
  reloadSensitive: () => void;
  setSensitive: (category: SensitiveCategory, mode: SensitiveMode) => void;
};

const SettingsContext = createContext<SettingsValue | null>(null);

export function SettingsProvider({
  children,
  accountScope,
}: {
  children: ReactNode;
  accountScope?: string;
}) {
  const sensitiveKey = accountScope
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
    generalizationSetting?.key === sensitiveKey
      ? generalizationSetting.enabled
      : null;
  const [loadedScope, setLoadedScope] = useState<string>();
  const [pendingWrites, setPendingWrites] = useState(0);
  const sensitiveReady = loadedScope === sensitiveKey && pendingWrites === 0;
  const [sensitive, setAll] = useState<SensitiveSettings>(DEFAULT_SENSITIVE);
  const [sensitiveError, setSensitiveError] = useState<string>();
  const [reload, setReload] = useState(0);
  const reloadSensitive = useCallback(() => setReload((n) => n + 1), []);
  const activeScope = useRef<string | undefined>(undefined);

  useEffect(() => {
    let active = true;
    activeScope.current = sensitiveKey;
    preferences
      .loadGeneralization(sensitiveKey)
      .then((enabled) => {
        if (active) {
          setGeneralizationSetting({ key: sensitiveKey, enabled });
          setGeneralizationError(undefined);
        }
      })
      .catch(() => {
        if (active) {
          setGeneralizationSetting(undefined);
          setGeneralizationError(
            '문장 추상화 설정을 읽지 못했어요. 설정을 다시 불러와 주세요.',
          );
        }
      });
    preferences
      .load(sensitiveKey)
      .then((saved) => {
        if (active) {
          setAll(saved);
          setSensitiveError(undefined);
        }
      })
      .catch(() => {
        if (active) {
          setAll(STRICT_SENSITIVE);
          setSensitiveError(
            '저장된 설정을 읽지 못해 모든 민감표현을 가리고 있어요.',
          );
        }
      })
      .finally(() => {
        if (active) setLoadedScope(sensitiveKey);
      });
    return () => {
      active = false;
      activeScope.current = undefined;
    };
  }, [sensitiveKey, reload]);

  const setSensitive = useCallback(
    (category: SensitiveCategory, mode: SensitiveMode) => {
      setPendingWrites((count) => count + 1);
      void preferences
        .save(sensitiveKey, category, mode)
        .then((saved) => {
          if (activeScope.current === sensitiveKey) {
            setAll(saved);
            setSensitiveError(undefined);
          }
        })
        .catch(() => {
          if (activeScope.current === sensitiveKey)
            setSensitiveError(
              '설정을 저장하지 못했어요. 기존 설정을 유지했으니 다시 선택해 주세요.',
            );
        })
        .finally(() => setPendingWrites((count) => count - 1));
    },
    [sensitiveKey],
  );

  const setGeneralization = useCallback(
    (enabled: boolean) => {
      setPendingWrites((n) => n + 1);
      void preferences
        .saveGeneralization(sensitiveKey, enabled)
        .then(() => {
          if (activeScope.current === sensitiveKey) {
            setGeneralizationSetting({ key: sensitiveKey, enabled });
            setGeneralizationError(undefined);
          }
        })
        .catch(() => {
          if (activeScope.current === sensitiveKey)
            setGeneralizationError(
              '문장 추상화 설정을 저장하지 못했어요. 다시 시도해 주세요.',
            );
        })
        .finally(() => setPendingWrites((n) => n - 1));
    },
    [sensitiveKey],
  );

  const value = useMemo(
    () => ({
      sensitive,
      sensitiveReady,
      generalization,
      generalizationError,
      setGeneralization,
      sensitiveError,
      reloadSensitive,
      setSensitive,
      reviewMode,
      setReviewMode,
    }),
    [
      sensitive,
      sensitiveReady,
      generalization,
      generalizationError,
      setGeneralization,
      sensitiveError,
      reloadSensitive,
      setSensitive,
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
