import { SafetyPreferences } from './SafetyPreferences';
import AsyncStorage from '@react-native-async-storage/async-storage';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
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
const MODES: readonly SensitiveMode[] = ['mask', 'meaning', 'notify'];

export type ReviewMode = 'always' | 'ambiguous';
export const REVIEW_MODE_LABELS: Record<ReviewMode, string> = {
  always: '항상 확인',
  ambiguous: '애매할 때만 확인',
};
const REVIEW_MODE_KEY = 'emotion-diary/review-mode/v1';

type SettingsValue = {
  reviewMode: ReviewMode | null;
  setReviewMode: (mode: ReviewMode) => Promise<void>;
  sensitiveReady: boolean;
  sensitive: SensitiveSettings;
  setSensitive: (category: SensitiveCategory, mode: SensitiveMode) => void;
};

const SettingsContext = createContext<SettingsValue | null>(null);

function parse(raw: string | null): SensitiveSettings {
  if (!raw) return DEFAULT_SENSITIVE;
  try {
    const saved = JSON.parse(raw)?.sensitive ?? {};
    const result = { ...DEFAULT_SENSITIVE };
    for (const key of Object.keys(result) as SensitiveCategory[])
      if (MODES.includes(saved[key])) result[key] = saved[key];
    return result;
  } catch {
    return STRICT_SENSITIVE;
  }
}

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

  const [loadedScope, setLoadedScope] = useState<string>();
  const sensitiveReady = loadedScope === sensitiveKey;
  const [sensitive, setAll] = useState<SensitiveSettings>(DEFAULT_SENSITIVE);

  useEffect(() => {
    let active = true;
    AsyncStorage.getItem(sensitiveKey)
      .then((raw) => {
        if (active) setAll(parse(raw));
      })
      .catch(() => {
        if (active) setAll(STRICT_SENSITIVE);
      })
      .finally(() => {
        if (active) setLoadedScope(sensitiveKey);
      });
    return () => {
      active = false;
    };
  }, [sensitiveKey]);

  const setSensitive = useCallback(
    (category: SensitiveCategory, mode: SensitiveMode) => {
      setAll((current) => {
        const next = { ...current, [category]: mode };
        AsyncStorage.setItem(
          sensitiveKey,
          JSON.stringify({ sensitive: next }),
        ).catch(() => undefined);
        return next;
      });
    },
    [sensitiveKey],
  );

  const value = useMemo(
    () => ({
      sensitive,
      sensitiveReady,
      setSensitive,
      reviewMode,
      setReviewMode,
    }),
    [sensitive, sensitiveReady, setSensitive, reviewMode, setReviewMode],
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
