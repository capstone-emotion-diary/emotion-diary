import { useCallback, useEffect, useRef, useState } from 'react';
import { useFocusEffect } from '@react-navigation/native';
import { AccessibilityInfo } from 'react-native';

import type { BackgroundConversation } from '../../modules/local-identity';
import type { Confirmation } from '../../modules/local-identity/pipeline-types';
import type { LinkMention } from '../../modules/local-identity/types';
import { useAuth } from '../auth/AuthContext';
import { SendCheckSheet } from '../components/SendCheckSheet';
import { WhoCheckSheet } from '../components/WhoCheckSheet';
import { ConversationScreen } from '../screens/ConversationScreen';
import { useSettings } from '../settings/SettingsContext';
import { useConversations } from './ConversationsContext';
import { previewDeviceMasking, sentDeviceMasking } from './deviceSentContent';
import { localId, type LocalConversation } from './local';
import { createReplyReveal, type ReplyRevealPlan } from './replyReveal';
import type { SentContent, WhoChoice } from './sendCheck';

type Prompt =
  | {
      kind: 'identity';
      mention: LinkMention;
      quote: string;
      finish: (choice: Confirmation | null) => void;
    }
  | {
      kind: 'review';
      content: SentContent;
      finish: (confirmed: boolean | null) => void;
    };

const sending = new Set<string>();

async function isPending(
  client: BackgroundConversation,
  sessionId: string,
  requestId: string,
) {
  const session = (await client.sessions()).find(
    ({ session_id }) => session_id === sessionId,
  );
  return session?.pending_request_ids.includes(requestId) ?? false;
}

function sendError(error: unknown, pending: boolean): string {
  const message = error instanceof Error ? error.message : '';
  if (message === 'android_conversation_unavailable')
    return '이 기기에서 보내려면 Android 개발 빌드가 필요해요.';
  if (message.includes('conversation_config_missing'))
    return '이 기기에 대화 서버 설정이 필요해요.';
  if (message === 'unmasked_contact')
    return '연락처가 가려지지 않아 보내지 않았어요. 메시지를 확인해 주세요.';
  if (message === 'bedrock_outcome_unknown')
    return '모델이 답변을 마쳤는지 확인할 수 없어요. 같은 메시지로 결과를 다시 확인할 수 있어요.';
  return pending
    ? '답변을 받지 못했어요. 보내기를 다시 누르면 같은 요청의 결과를 확인해요.'
    : '보내지 못했어요. 기기 모델과 서버 연결을 확인한 뒤 다시 시도해 주세요.';
}

export function ConnectedConversation({
  conversation,
  onBack,
  onSettings,
  onWrapUp,
  memoryDiaryAction,
}: {
  conversation: LocalConversation;
  onBack: () => void;
  onSettings: () => void;
  onWrapUp?: (sessionId: string) => void;
  memoryDiaryAction?: (ids: string[]) => (() => void) | undefined;
}) {
  const { deviceConversations, updateDeviceConversation, recordDeviceTurn } =
    useConversations();
  const { reviewMode } = useSettings();
  const { openConversation } = useAuth();
  const { id, style } = conversation;
  const device = deviceConversations[id];
  const [prompt, setPrompt] = useState<Prompt>();
  const [choice, setChoice] = useState<WhoChoice>();
  const [notice, setNotice] = useState('');
  const [processing, setProcessing] =
    useState<LocalConversation['processing']>();
  const [replyReveal, setReplyReveal] = useState<{
    messageId: string;
    plan: ReplyRevealPlan;
  }>();
  const motionPreferences = useRef<{
    reduceMotion?: boolean;
    screenReader?: boolean;
  }>({});
  const cancelPrompt = useRef<(() => void) | undefined>(undefined);
  const focusGeneration = useRef(0);
  const finishReply = useCallback((messageId: string) => {
    setReplyReveal((current) =>
      current?.messageId === messageId ? undefined : current,
    );
  }, []);

  useEffect(() => {
    let active = true;
    function monitor(
      preference: 'reduceMotion' | 'screenReader',
      event: 'reduceMotionChanged' | 'screenReaderChanged',
      read: () => Promise<boolean>,
    ) {
      let changed = false;
      function update(enabled: boolean) {
        if (!active) return;
        motionPreferences.current[preference] = enabled;
        if (enabled) setReplyReveal(undefined);
      }
      const subscription = AccessibilityInfo.addEventListener(
        event,
        (enabled) => {
          changed = true;
          update(enabled);
        },
      );
      void read()
        .then((enabled) => {
          if (!changed) update(enabled);
        })
        .catch(() => {});
      return subscription;
    }
    const motion = monitor('reduceMotion', 'reduceMotionChanged', () =>
      AccessibilityInfo.isReduceMotionEnabled(),
    );
    const reader = monitor('screenReader', 'screenReaderChanged', () =>
      AccessibilityInfo.isScreenReaderEnabled(),
    );
    return () => {
      active = false;
      motion.remove();
      reader.remove();
    };
  }, []);

  useFocusEffect(
    useCallback(
      () => () => {
        focusGeneration.current++;
        cancelPrompt.current?.();
        setReplyReveal(undefined);
      },
      [],
    ),
  );

  function ask<Result>(
    createPrompt: (finish: (result: Result | null) => void) => Prompt,
  ) {
    return new Promise<Result | null>((resolve) => {
      const finish = (result: Result | null) => {
        cancelPrompt.current = undefined;
        setPrompt(undefined);
        resolve(result);
      };
      setChoice(undefined);
      cancelPrompt.current = () => finish(null);
      setPrompt(createPrompt(finish));
    });
  }

  async function send(text: string) {
    if (sending.has(id)) {
      setNotice('이전 메시지의 처리가 끝나면 다시 눌러 주세요.');
      return false;
    }
    sending.add(id);
    setReplyReveal(undefined);
    const generation = focusGeneration.current;
    const focused = () => generation === focusGeneration.current;
    const pending = device?.pending;
    const requestId = pending?.requestId ?? localId('turn');
    let sessionId = device?.sessionId;
    let client: BackgroundConversation | undefined;
    let attempted = !!pending;
    let acknowledged = false;
    setNotice('');
    setProcessing(pending ? 'waiting' : 'masking');
    try {
      client = await openConversation();
      if (!focused()) return false;
      if (!sessionId) {
        sessionId = await client.create(id, style);
        updateDeviceConversation(id, { sessionId });
      }
      if (!focused()) return false;
      const confirmations: Confirmation[] = [];
      if (!pending) {
        const prepared = await client.prepare(sessionId, requestId, text);
        if (!focused()) return false;
        const resolved = new Set(
          prepared.plans
            .filter((plan) => plan.action !== 'unresolved')
            .map((plan) => plan.mentionId),
        );
        for (const mention of prepared.bundle.mentions) {
          if (resolved.has(mention.mention_id)) continue;
          const selected = await ask<Confirmation>((finish) => ({
            kind: 'identity',
            mention,
            quote: prepared.text,
            finish,
          }));
          if (!selected || !focused()) return false;
          confirmations.push(selected);
        }
        if (reviewMode === 'always') {
          const confirmed = await ask<boolean>((finish) => ({
            kind: 'review',
            content: previewDeviceMasking(prepared),
            finish,
          }));
          if (!confirmed || !focused()) return false;
        }
        updateDeviceConversation(id, { pending: { requestId, text } });
        attempted = true;
        setProcessing('waiting');
      }
      const result = pending
        ? await client.send(sessionId, requestId)
        : await client.finalizeAndSend(sessionId, requestId, confirmations);
      acknowledged = true;
      const { prepared, finalized } = await client.sentMasking(
        sessionId,
        requestId,
      );
      const { memory } = result as typeof result & {
        memory: { status: string; sources: { request_id: string }[] };
      };
      const { reduceMotion, screenReader } = motionPreferences.current;
      if (focused() && reduceMotion === false && screenReader === false) {
        const plan = createReplyReveal(result.restored_text);
        if (plan) setReplyReveal({ messageId: requestId + '-reply', plan });
      }
      recordDeviceTurn(id, {
        requestId,
        text: prepared.text,
        reply: result.restored_text,
        sentContent: sentDeviceMasking(finalized),
        masked: finalized.payload.entity_refs.length > 0,
        memorySources: memory.status === 'provided' ? memory.sources.length : 0,
        memorySourceIds:
          memory.status === 'provided'
            ? memory.sources.map((item) => item.request_id)
            : [],
      });
      updateDeviceConversation(id, { pending: undefined });
      return true;
    } catch (error) {
      // A finalized request may already be in the outbox. Retry it by ID.
      const retry =
        attempted &&
        (acknowledged ||
          (client && sessionId
            ? await isPending(client, sessionId, requestId).catch(() => true)
            : true));
      if (!retry) updateDeviceConversation(id, { pending: undefined });
      if (focused()) setNotice(sendError(error, retry));
      return false;
    } finally {
      sending.delete(id);
      setProcessing(undefined);
    }
  }

  const completedSession =
    !processing &&
    !replyReveal &&
    !device?.pending &&
    conversation.messages.some((message) => message.from === 'ai')
      ? device?.sessionId
      : undefined;
  return (
    <>
      <ConversationScreen
        conversation={{ ...conversation, processing }}
        onBack={onBack}
        onSettings={onSettings}
        onSendText={send}
        initialDraft={device?.pending?.text}
        draftLocked={!!device?.pending}
        sendNotice={notice}
        wireContent
        replyReveal={replyReveal}
        onReplyRevealed={finishReply}
        memoryDiaryAction={memoryDiaryAction}
        onWrapUp={
          completedSession && onWrapUp
            ? () => onWrapUp(completedSession)
            : undefined
        }
      />
      {prompt?.kind === 'review' && (
        <SendCheckSheet
          visible
          {...prompt.content}
          onCancel={() => prompt.finish(null)}
          onSend={() => prompt.finish(true)}
        />
      )}
      {prompt?.kind === 'identity' && (
        <WhoCheckSheet
          visible
          organization={prompt.mention.type === 'ORGANIZATION'}
          allowNotName={false}
          who={{
            partId: prompt.mention.mention_id,
            surface: prompt.mention.surface,
            quote: prompt.quote,
            candidates: prompt.mention.candidates.map((candidate) => ({
              entityId: candidate.entity_id,
              name: candidate.canonical,
              aliases: candidate.aliases ?? [],
              confirmed: candidate.status === 'confirmed',
            })),
          }}
          choice={choice}
          onChoice={setChoice}
          onCancel={() => prompt.finish(null)}
          onConfirm={() => {
            if (!choice || choice.kind === 'not_name') return;
            prompt.finish({
              mentionId: prompt.mention.mention_id,
              action: choice.kind,
              ...(choice.kind === 'existing'
                ? { entityId: choice.entityId }
                : {}),
            });
          }}
        />
      )}
    </>
  );
}
