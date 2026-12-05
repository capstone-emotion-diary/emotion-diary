import {
  DEFAULT_SENSITIVE,
  STRICT_SENSITIVE,
  type SensitiveCategory,
  type SensitiveMode,
  type SensitiveSettings,
} from './sensitivePolicy.ts';

type Storage = {
  getItem(key: string): Promise<string | null>;
  setItem(key: string, value: string): Promise<void>;
};

function decode(raw: string | null): SensitiveSettings {
  if (raw === null) return { ...DEFAULT_SENSITIVE };
  const settings = JSON.parse(raw)?.sensitive;
  if (!settings || typeof settings !== 'object' || Array.isArray(settings))
    throw new Error('invalid_sensitive_settings');
  const result = { ...DEFAULT_SENSITIVE };
  for (const key of Object.keys(result) as SensitiveCategory[]) {
    if (!Object.hasOwn(settings, key)) continue;
    if (!['mask', 'meaning', 'notify'].includes(settings[key]))
      throw new Error('invalid_sensitive_settings');
    result[key] = settings[key];
  }
  return result;
}

export function sensitivePreferences(storage: Storage) {
  const pending = new Map<string, Promise<unknown>>();
  function inOrder<T>(key: string, work: () => Promise<T>) {
    const result = (pending.get(key) ?? Promise.resolve()).then(work, work);
    pending.set(key, result);
    const release = () => {
      if (pending.get(key) === result) pending.delete(key);
    };
    void result.then(release, release);
    return result;
  }
  return {
    loadGeneralization: (key: string) =>
      inOrder('generalization/' + key, async () => {
        const value = await storage.getItem('generalization/' + key);
        if (value === null || value === 'off') return false;
        if (value === 'on') return true;
        throw new Error('invalid_generalization_setting');
      }),
    saveGeneralization: (key: string, enabled: boolean) =>
      inOrder('generalization/' + key, () =>
        storage.setItem('generalization/' + key, enabled ? 'on' : 'off'),
      ),
    load: (key: string) =>
      inOrder(key, async () => decode(await storage.getItem(key))),
    save: (key: string, category: SensitiveCategory, mode: SensitiveMode) =>
      inOrder(key, async () => {
        // Read failure may be temporary. Preserve the previous persisted value until a write can safely succeed.
        const raw = await storage.getItem(key);
        let settings: SensitiveSettings;
        try {
          settings = decode(raw);
        } catch {
          settings = { ...STRICT_SENSITIVE };
        }
        const next = { ...settings, [category]: mode };
        await storage.setItem(key, JSON.stringify({ sensitive: next }));
        return next;
      }),
  };
}
