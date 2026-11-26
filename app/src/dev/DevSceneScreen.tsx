import { useState } from 'react';

import { MaskTypePicker } from '../components/MaskTypePicker';
import { SendCheckSheet } from '../components/SendCheckSheet';
import { SentContentSheet } from '../components/SentContentSheet';
import { WhoCheckSheet } from '../components/WhoCheckSheet';
import type { LocalConversation } from '../conversation/local';
import type {
  MaskedPart,
  MaskItem,
  MaskPick,
  WhoChoice,
} from '../conversation/sendCheck';
import { ConversationScreen } from '../screens/ConversationScreen';
import type { MaskType } from '../theme/tokens';
import type { DevScene } from './DevPreviewScreen';
import {
  sampleConversations,
  sampleErrorConversation,
  sampleSafetyConversation,
  sampleSendItems,
  sampleSendParts,
  sampleSendText,
  sampleSentItems,
  sampleSentParts,
  sampleWho,
} from './samples';

type DevSceneScreenProps = {
  scene: DevScene;
  onBack: () => void;
  onSettings: () => void;
};

const base = sampleConversations[0];

// 02-1을 띄울 때의 대화: 마지막 내 메시지가 "보내기 전 확인 중"
const checkingConversation: LocalConversation = {
  ...base,
  processing: undefined,
  pendingCount: 0,
  messages: [
    {
      id: 'dev-checking',
      from: 'user',
      text: sampleSendText,
      checking: true,
    },
  ],
};

const sentConversation: LocalConversation = {
  ...base,
  processing: undefined,
  messages: base.messages.slice(0, 2),
};

const LABELS: Record<Exclude<MaskType, 'SENSITIVE'>, string> = {
  PERSON: '사람 B',
  ORG: '기관 A',
  PHONE: '전화 A',
  EMAIL: '이메일 A',
  ADDRESS: '주소 B',
};
const SENSITIVE_LABELS = {
  건강: '건강 문제',
  '종교·신념': '종교 관련',
  '정치 성향': '정치 성향',
  '그 밖의 민감정보': '민감정보',
} as const;

// 개발 빌드 전용: 01 대화 위에 5단계 시트·카드를 띄운다.
// 02-1의 풀기·가리기는 이 미리보기 안에서만 화면 상태로 바꾼다(마스킹 모듈과 연결 안 함).
export function DevSceneScreen({
  scene,
  onBack,
  onSettings,
}: DevSceneScreenProps) {
  const [parts, setParts] = useState<MaskedPart[]>(sampleSendParts);
  const [items, setItems] = useState<MaskItem[]>(sampleSendItems);
  // Figma처럼 모델이 고른 후보(김수정)가 먼저 선택돼 있다.
  const [whoChoice, setWhoChoice] = useState<WhoChoice | undefined>({
    kind: 'existing',
    entityId: sampleWho.candidates[0].entityId,
  });
  const [picking, setPicking] = useState<
    { word: string; id?: string } | undefined
  >(scene === 'maskPicker' ? { word: '보람', id: 'g1' } : undefined);
  const [sheetOpen, setSheetOpen] = useState(true);
  const [safety, setSafety] = useState(true);

  const conversation =
    scene === 'errors'
      ? sampleErrorConversation
      : scene === 'safety'
        ? sampleSafetyConversation
        : scene === 'sentContent'
          ? sentConversation
          : checkingConversation;

  // 같은 대상(같은 가림 표시)은 한 번에 푼다. id는 가릴 항목 id나 문장 속 가림 표시 id.
  const release = (id: string) => {
    const label = items.find((i) => i.id === id)?.label;
    const target = parts.find(
      (p) => p.kind === 'mask' && (p.id === id || p.label === label),
    );
    if (target?.kind !== 'mask') return;
    setParts((list) =>
      list.map((p) =>
        p.kind === 'mask' && p.label === target.label
          ? { kind: 'text', text: p.original }
          : p,
      ),
    );
    setItems((list) => list.filter((i) => i.label !== target.label));
  };

  const pick = (choice: MaskPick) => {
    if (!picking) return;
    const label =
      choice.type === 'SENSITIVE'
        ? SENSITIVE_LABELS[choice.category]
        : LABELS[choice.type];
    const id = picking.id ?? `w-${picking.word}`;
    const mask: MaskedPart = {
      kind: 'mask',
      id,
      label,
      type: choice.type,
      sent: label,
      original: picking.word,
    };
    setParts((list) =>
      list.flatMap((p): MaskedPart[] => {
        if (p.kind === 'suggestion' && p.id === picking.id) return [mask];
        if (p.kind !== 'text' || picking.id) return [p];
        const words = p.text.split(/\s+/);
        const at = words.indexOf(picking.word);
        if (at < 0) return [p];
        return [
          { kind: 'text', text: words.slice(0, at).join(' ') },
          mask,
          { kind: 'text', text: words.slice(at + 1).join(' ') },
        ].filter((x) => x.kind !== 'text' || x.text) as MaskedPart[];
      }),
    );
    setItems((list) => [
      ...list,
      { id, label, type: choice.type, detail: picking.word },
    ]);
    setPicking(undefined);
  };

  return (
    <>
      <ConversationScreen
        conversation={conversation}
        onBack={onBack}
        onSettings={onSettings}
        onViewSent={
          scene === 'sentContent' ? () => setSheetOpen(true) : undefined
        }
        showSafety={scene === 'safety' && safety}
        onCloseSafety={() => setSafety(false)}
      />
      {(scene === 'sendCheck' || scene === 'maskPicker') && (
        <>
          <SendCheckSheet
            visible={sheetOpen}
            parts={parts}
            items={items}
            who={sampleWho}
            whoChoice={whoChoice}
            onWhoChoice={setWhoChoice}
            onRelease={release}
            onChangeSensitive={(id) => {
              const item = items.find((i) => i.id === id);
              if (item) setPicking({ word: item.detail.split(' · ')[0], id });
            }}
            onMaskSuggestion={(id) => {
              const s = parts.find(
                (p) => p.kind === 'suggestion' && p.id === id,
              );
              if (s?.kind === 'suggestion') setPicking({ word: s.text, id });
            }}
            onMaskWord={(word) => setPicking({ word })}
            onCancel={() => setSheetOpen(false)}
            onSend={() => setSheetOpen(false)}
          />
          <MaskTypePicker
            word={picking?.word}
            onPick={pick}
            onSkip={() => setPicking(undefined)}
          />
        </>
      )}
      {scene === 'whoCheck' && (
        <WhoCheckSheet
          visible={sheetOpen}
          who={sampleWho}
          choice={whoChoice}
          onChoice={setWhoChoice}
          onCancel={() => setSheetOpen(false)}
          onConfirm={() => setSheetOpen(false)}
        />
      )}
      {scene === 'sentContent' && (
        <SentContentSheet
          visible={sheetOpen}
          parts={sampleSentParts}
          items={sampleSentItems}
          onClose={() => setSheetOpen(false)}
        />
      )}
    </>
  );
}
