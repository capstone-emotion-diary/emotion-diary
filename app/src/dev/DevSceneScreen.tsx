import { useState } from 'react';

import { MessageReview } from '../components/MessageReview';
import { SentContentSheet } from '../components/SentContentSheet';
import { WhoCheckSheet } from '../components/WhoCheckSheet';
import type { LocalConversation } from '../conversation/local';
import type { WhoChoice } from '../conversation/sendCheck';
import { ConversationScreen } from '../screens/ConversationScreen';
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

// 개발 빌드 전용: 01 대화 위에 5단계 시트·카드를 띄운다.
// 02-1의 풀기·가리기는 이 미리보기 안에서만 화면 상태로 바꾼다(마스킹 모듈과 연결 안 함).
export function DevSceneScreen({
  scene,
  onBack,
  onSettings,
}: DevSceneScreenProps) {
  // Figma처럼 모델이 고른 후보(김수정)가 먼저 선택돼 있다.
  const [whoChoice, setWhoChoice] = useState<WhoChoice | undefined>({
    kind: 'existing',
    entityId: sampleWho.candidates[0].entityId,
  });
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
      {sheetOpen && (scene === 'sendCheck' || scene === 'maskPicker') && (
        <MessageReview
          initialParts={sampleSendParts}
          initialItems={sampleSendItems}
          who={sampleWho}
          initialChoice={whoChoice}
          initialPickerId={scene === 'maskPicker' ? 'g1' : undefined}
          onCancel={() => setSheetOpen(false)}
          onConfirm={() => setSheetOpen(false)}
        />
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
