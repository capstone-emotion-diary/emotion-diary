import { useCallback, useRef, useState } from 'react';
import { Text } from 'react-native';
import { useFocusEffect } from '@react-navigation/native';
import { openDeviceConversation } from '../../modules/local-identity';
import type { Confirmation } from '../../modules/local-identity/pipeline-types';
import type { LinkMention } from '../../modules/local-identity/types';
import { WhoCheckSheet } from '../components/WhoCheckSheet';
import { ConversationScreen } from '../screens/ConversationScreen';
import { useConversations } from './ConversationsContext';
import { localId, type LocalConversation } from './local';
import { sendTurn } from './sendTurn';
import type { WhoChoice } from './sendCheck';

type Prompt = {
  mention: LinkMention;
  quote: string;
  resolve: (value: Confirmation | null) => void;
};
const retries = new Map<string, { text: string; id: string }>();
const sending = new Set<string>();

export function ConnectedConversation({
  conversation,
  onBack,
  onSettings,
}: {
  conversation: LocalConversation;
  onBack: () => void;
  onSettings: () => void;
}) {
  const { recordTurn } = useConversations();
  const [prompt, setPrompt] = useState<Prompt>();
  const [choice, setChoice] = useState<WhoChoice>();
  const [notice, setNotice] = useState('');
  const [processing, setProcessing] =
    useState<LocalConversation['processing']>();
  const pending = useRef<Prompt | undefined>(undefined);
  const generation = useRef(0);
  const finish = useCallback((value: Confirmation | null) => {
    pending.current?.resolve(value);
    pending.current = undefined;
    setPrompt(undefined);
    setChoice(undefined);
  }, []);
  useFocusEffect(
    useCallback(
      () => () => {
        generation.current++;
        finish(null);
        setProcessing(undefined);
      },
      [finish],
    ),
  );

  async function send(text: string) {
    const key = conversation.id;
    if (sending.has(key)) return false;
    sending.add(key);
    const current = generation.current;
    const active = () => generation.current === current;
    setNotice('');
    setProcessing('masking');
    try {
      const client = await openDeviceConversation();
      const sid = await client.create(key, conversation.style);
      const previous = retries.get(key);
      if (previous && previous.text !== text) {
        throw new Error('local_turn_pending');
      }
      const rid = previous?.id ?? localId('turn');
      const result = await sendTurn(
        client,
        sid,
        rid,
        text,
        (mention) =>
          new Promise((resolve) => {
            const question = { mention, quote: text, resolve };
            pending.current = question;
            setPrompt(question);
          }),
        () => {
          retries.set(key, { id: rid, text });
          setProcessing('waiting');
        },
        active,
      );
      if (!result) return false;
      retries.delete(key);
      recordTurn(key, rid, text, result.restored_text);
      return true;
    } catch (err) {
      const message = err instanceof Error ? err.message : '';
      if (message === 'stale_registry_prepare_new_request') retries.delete(key);
      if (active())
        setNotice(
          message === 'local_turn_pending'
            ? '이전 메시지의 전송 결과를 먼저 확인해 주세요.'
            : message.includes('Android')
              ? '이 기기에서는 마스킹 모듈을 사용할 수 없어요. Android 개발 빌드에서 열어 주세요.'
              : '전송을 완료하지 못했어요. 기기의 모델 및 대화 서버 설정을 확인하고 같은 메시지로 다시 시도해 주세요.',
        );
      return false;
    } finally {
      sending.delete(key);
      if (active()) setProcessing(undefined);
    }
  }
  return (
    <>
      {!!notice && <Text accessibilityRole="alert">{notice}</Text>}
      <ConversationScreen
        conversation={{ ...conversation, processing }}
        onBack={onBack}
        onSettings={onSettings}
        onSend={send}
        initialDraft={retries.get(conversation.id)?.text}
      />
      {prompt && (
        <WhoCheckSheet
          visible
          who={{
            surface: prompt.mention.surface,
            quote: prompt.quote,
            candidates: prompt.mention.candidates.map((c) => ({
              entityId: c.entity_id,
              name: c.canonical,
              aliases: c.aliases ?? [],
              confirmed: c.status === 'confirmed',
            })),
          }}
          allowNotName={false}
          choice={choice}
          onChoice={setChoice}
          onCancel={() => finish(null)}
          onConfirm={() => {
            if (!choice || choice.kind === 'not_name') return;
            finish({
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
