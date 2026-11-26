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

// 08-1 민감정보 처리: 종류마다 서버로 보낼 때 어떻게 바꿀지.
// mask = 가리기([민감정보]), meaning = 뜻만 남기기(정해진 대체 문구), notify = 알려주기만.
// 아직 마스킹 파이프라인에는 연결하지 않았다. 화면에서 고른 값만 이 폰에 저장한다.
export type SensitiveCategory = 'health' | 'religion' | 'politics' | 'other';
export type SensitiveMode = 'mask' | 'meaning' | 'notify';
export type SensitiveSettings = Record<SensitiveCategory, SensitiveMode>;

export const DEFAULT_SENSITIVE: SensitiveSettings = {
  health: 'meaning',
  religion: 'meaning',
  politics: 'meaning',
  other: 'mask',
};

// 개인정보가 아닌 화면 설정만 저장한다. 원문·이름·대응표는 넣지 않는다.
const STORAGE_KEY = 'emotion-diary/settings/v1';
const MODES: readonly SensitiveMode[] = ['mask', 'meaning', 'notify'];

type SettingsValue = {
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
    // 손상된 값은 버리고 기본값으로 시작한다.
    return DEFAULT_SENSITIVE;
  }
}

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [sensitive, setAll] = useState<SensitiveSettings>(DEFAULT_SENSITIVE);

  useEffect(() => {
    let active = true;
    AsyncStorage.getItem(STORAGE_KEY)
      .then((raw) => active && setAll(parse(raw)))
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  const setSensitive = useCallback(
    (category: SensitiveCategory, mode: SensitiveMode) => {
      setAll((current) => {
        const next = { ...current, [category]: mode };
        AsyncStorage.setItem(
          STORAGE_KEY,
          JSON.stringify({ sensitive: next }),
        ).catch(() => undefined);
        return next;
      });
    },
    [],
  );

  const value = useMemo(
    () => ({ sensitive, setSensitive }),
    [sensitive, setSensitive],
  );
  return (
    <SettingsContext.Provider value={value}>
      {children}
    </SettingsContext.Provider>
  );
}

export function useSettings(): SettingsValue {
  const value = useContext(SettingsContext);
  if (!value) throw new Error('SettingsProvider_missing');
  return value;
}
