import { useCallback, useLayoutEffect, useRef } from 'react';
import { Platform } from 'react-native';

import { useSettings } from './SettingsContext';

// Recheck just before the first dispatch. A retry reuses that request's payload.
export function useEditGeneralization() {
  const { generalization, generalizationReady } = useSettings();
  const value =
    Platform.OS === 'android'
      ? generalizationReady
        ? generalization
        : null
      : false;
  const current = useRef(value);
  useLayoutEffect(() => {
    current.current = value;
    return () => {
      current.current = null;
    };
  }, [value]);
  return useCallback(() => {
    const enabled = current.current;
    if (enabled === null) throw new Error('privacy_settings_loading');
    return {
      enabled,
      assertCurrent: () => {
        if (current.current !== enabled)
          throw new Error('privacy_settings_changed');
      },
    };
  }, []);
}
