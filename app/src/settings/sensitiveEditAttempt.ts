import {
  policyKey,
  reviewSensitive,
  type SensitiveSettings,
} from './sensitivePolicy.ts';

export type SensitiveEditAttempt = {
  approved?: { policyKey: string; values: string[] };
  dispatched?: boolean;
  beforeDispatch?: () => void;
};

export async function approvedEditValues(
  attempt: SensitiveEditAttempt,
  values: string[],
  getSettings: () => SensitiveSettings | undefined,
  confirm: (message: string) => Promise<boolean>,
): Promise<string[]> {
  if (attempt.dispatched && attempt.approved) return attempt.approved.values;
  const settings = getSettings();
  if (!settings) throw new Error('privacy_settings_loading');
  const key = policyKey(settings);
  const edits = values.map(
    (text) =>
      reviewSensitive({ parts: [{ kind: 'text', text }], items: [] }, settings)
        .content,
  );
  const changes = edits.flatMap(({ items }) =>
    items.map(
      (item) =>
        item.detail +
        ' → ' +
        item.label +
        (item.note ? ' (' + item.note + ')' : ''),
    ),
  );
  if (changes.length && !(await confirm(changes.join('\n'))))
    throw new Error('sensitive_edit_cancelled');
  const current = getSettings();
  if (!current || policyKey(current) !== key)
    throw new Error('privacy_settings_changed');
  const protectedValues = edits.map(({ parts }) =>
    parts
      .map((part) => (part.kind === 'text' ? part.text : part.sent))
      .join(''),
  );
  attempt.beforeDispatch = () => {
    if (attempt.dispatched) return;
    const latest = getSettings();
    if (!latest || policyKey(latest) !== key)
      throw new Error('privacy_settings_changed');
    attempt.dispatched = true;
  };
  attempt.approved = { policyKey: key, values: protectedValues };
  return protectedValues;
}
