import AsyncStorage from '@react-native-async-storage/async-storage';
import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from 'react';
const Safety = createContext<{
  enabled: boolean;
  toggle?: () => Promise<void>;
}>({ enabled: true });
export function SafetyPreferences({
  children,
  accountScope = 'demo',
}: {
  children: ReactNode;
  accountScope?: string;
}) {
  const key = 'emotion-diary/safety/v1/' + accountScope;
  const [enabled, setEnabled] = useState(true);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let active = true;
    AsyncStorage.getItem(key)
      .then((value) => {
        if (active) {
          setEnabled(value !== 'off');
          setReady(true);
        }
      })
      .catch(() => {
        if (active) setReady(true);
      });
    return () => {
      active = false;
    };
  }, [key]);
  async function toggle() {
    setReady(false);
    try {
      await AsyncStorage.setItem(key, enabled ? 'off' : 'on');
      setEnabled(!enabled);
    } finally {
      setReady(true);
    }
  }
  return (
    <Safety.Provider
      value={{ enabled: ready && enabled, toggle: ready ? toggle : undefined }}
    >
      {children}
    </Safety.Provider>
  );
}
export const useSafetyPreferences = () => useContext(Safety);
