type Storage = {
  getItem(key: string): Promise<string | null>;
  setItem(key: string, value: string): Promise<void>;
};

export function generalizationPreferences(storage: Storage) {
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
    load: (key: string) =>
      inOrder('generalization/' + key, async () => {
        const value = await storage.getItem('generalization/' + key);
        if (value === null || value === 'off') return false;
        if (value === 'on') return true;
        throw new Error('invalid_generalization_setting');
      }),
    save: (key: string, enabled: boolean) =>
      inOrder('generalization/' + key, () =>
        storage.setItem('generalization/' + key, enabled ? 'on' : 'off'),
      ),
  };
}
