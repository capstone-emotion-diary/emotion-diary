import { useState } from 'react';
import type { SensitiveSettings } from '../settings/sensitivePolicy';
import { localId } from '../conversation/local';
import { maskSelection, type WordSelection } from '../conversation/review';
import type {
  MaskedPart,
  MaskItem,
  SentContent,
  WhoCheck,
  WhoChoice,
} from '../conversation/sendCheck';
import { MaskTypePicker } from './MaskTypePicker';
import { SendCheckSheet } from './SendCheckSheet';

type Props = {
  heading?: string;
  confirmLabel?: string;
  initialParts: MaskedPart[];
  initialItems?: MaskItem[];
  who?: WhoCheck;
  initialChoice?: WhoChoice;
  initialPickerId?: string;
  detectionFailed?: boolean;
  sensitiveSettings?: SensitiveSettings;
  onCancel: () => void;
  onConfirm: (content: SentContent) => void;
};

export function MessageReview({
  heading,
  confirmLabel,
  initialParts,
  initialItems = [],
  who,
  initialChoice,
  initialPickerId,
  detectionFailed,
  sensitiveSettings,
  onCancel,
  onConfirm,
}: Props) {
  const [parts, setParts] = useState(initialParts);
  const [choice, setChoice] = useState(initialChoice);
  const shown = parts.map((p): MaskedPart =>
    choice?.kind === 'not_name' && p.kind === 'mask' && p.id === who?.partId
      ? { kind: 'text', text: p.original }
      : p,
  );
  function selectionForId(id?: string): WordSelection | undefined {
    const partIndex = shown.findIndex((p) => p.kind !== 'text' && p.id === id);
    const part = shown[partIndex];
    if (!part) return;
    return {
      partIndex,
      start: 0,
      end: part.kind === 'mask' ? part.original.length : part.text.length,
    };
  }
  const [selection, setSelection] = useState<WordSelection | undefined>(() =>
    selectionForId(initialPickerId),
  );
  const picked = selection && shown[selection.partIndex];
  const word =
    selection &&
    picked &&
    (picked.kind === 'mask' ? picked.original : picked.text).slice(
      selection.start,
      selection.end,
    );
  const items: MaskItem[] = [];
  const seen = new Set<string>();
  for (const part of shown) {
    if (part.kind !== 'mask') continue;
    const seed =
      part.type !== 'SENSITIVE' &&
      part.sent.startsWith('[') &&
      initialParts.find((p) => p.kind === 'mask' && p.sent === part.sent);
    const key = seed && seed.kind === 'mask' ? seed.id : part.id;
    if (seen.has(key)) continue;
    seen.add(key);
    let detail =
      initialItems.find((item) => item.id === key)?.detail ?? part.original;
    if (who && key === who.partId && choice) {
      const candidate =
        choice.kind === 'existing'
          ? who.candidates.find((c) => c.entityId === choice.entityId)
          : undefined;
      detail = candidate
        ? [candidate.name, ...candidate.aliases].join(' · ')
        : part.original;
    }
    items.push({
      id: part.id,
      type: part.type,
      label: part.label,
      detail,
      note:
        part.sensitiveMode === 'notify'
          ? '확인 후 원문 전송'
          : part.sensitiveMode
            ? '민감정보 설정'
            : initialItems.find((item) => item.id === key)?.note,
    });
  }

  return (
    <>
      <SendCheckSheet
        heading={heading}
        confirmLabel={confirmLabel}
        visible={!selection}
        detectionFailed={detectionFailed}
        parts={shown}
        items={items}
        who={who}
        whoChoice={choice}
        onWhoChoice={setChoice}
        onRelease={(id) => {
          const target = shown.find((p) => p.kind === 'mask' && p.id === id);
          if (target?.kind !== 'mask' || target.sensitiveMode) return;
          setParts(
            parts.map((p) =>
              p.kind === 'mask' &&
              (p.id === id ||
                (target.type !== 'SENSITIVE' &&
                  target.sent.startsWith('[') &&
                  p.sent === target.sent))
                ? { kind: 'text', text: p.original }
                : p,
            ),
          );
        }}
        onChangeSensitive={(id) => setSelection(selectionForId(id))}
        onMaskSuggestion={(id) => setSelection(selectionForId(id))}
        onMaskWord={setSelection}
        onCancel={onCancel}
        onSend={() =>
          onConfirm({
            parts: shown.map((p) =>
              p.kind === 'suggestion' ? { kind: 'text', text: p.text } : p,
            ),
            items,
          })
        }
      />
      {selection && (
        <MaskTypePicker
          word={word}
          onSkip={() => setSelection(undefined)}
          onPick={(pick) => {
            setParts(
              maskSelection(
                parts,
                selection,
                pick,
                localId('mask'),
                sensitiveSettings,
              ),
            );
            setSelection(undefined);
          }}
        />
      )}
    </>
  );
}
