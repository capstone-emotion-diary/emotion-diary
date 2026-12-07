import { useCallback, useEffect, useRef, useState } from 'react';
import { MessageReview } from '../components/MessageReview';
import { WhoCheckSheet } from '../components/WhoCheckSheet';
import type { ReviewClient } from '../conversation/reviewedTurn';
import type {
  SentContent,
  WhoCheck,
  WhoChoice,
} from '../conversation/sendCheck';
import { localId } from '../conversation/local';
import { useEditGeneralization } from '../settings/useEditGeneralization';
import type { BackgroundConversation } from '../../modules/local-identity/conversation';
import {
  reviewDiaryEdit,
  startDiaryEditDispatch,
  type DiaryEditDispatch,
} from './reviewDiaryEdit';

type Prompt =
  | {
      kind: 'mask';
      initial: SentContent;
      accept: (content: SentContent) => void;
    }
  | { kind: 'person'; who: WhoCheck; accept: (choice: WhoChoice) => void };

export function useDiaryEditReview() {
  const snapshotGeneralization = useEditGeneralization();
  const [prompt, setPrompt] = useState<Prompt>();
  const [choice, setChoice] = useState<WhoChoice>();
  const rejectCurrent = useRef<(() => void) | undefined>(undefined);
  const mounted = useRef(false);
  const cancel = useCallback(() => {
    rejectCurrent.current?.();
    rejectCurrent.current = undefined;
    setPrompt(undefined);
  }, []);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      rejectCurrent.current?.();
    };
  }, []);

  const ask = useCallback(
    <T,>(make: (resolve: (value: T) => void) => Prompt) =>
      new Promise<T>((resolve, reject) => {
        const cancelled = () => reject(new Error('diary_edit_cancelled'));
        if (!mounted.current) return cancelled();
        rejectCurrent.current = cancelled;
        setChoice(undefined);
        setPrompt(
          make((value) => {
            if (rejectCurrent.current !== cancelled) return;
            rejectCurrent.current = undefined;
            setPrompt(undefined);
            resolve(value);
          }),
        );
      }),
    [],
  );

  const review = useCallback(
    async (
      client: ReviewClient & Pick<BackgroundConversation, 'generalizeTurn'>,
      sessionId: string,
      requestId: string,
      body: string,
    ) => {
      const { enabled, assertCurrent } = snapshotGeneralization();
      const result = await reviewDiaryEdit(
        client,
        sessionId,
        requestId,
        body,
        (initial) =>
          ask<SentContent>((accept) => ({ kind: 'mask', initial, accept })),
        (who) => ask<WhoChoice>((accept) => ({ kind: 'person', who, accept })),
        () => localId('diary-edit'),
        enabled ? client.generalizeTurn.bind(client) : undefined,
        assertCurrent,
      );
      return { ...result, assertCurrent };
    },
    [ask, snapshotGeneralization],
  );
  const dialog =
    prompt?.kind === 'mask' ? (
      <MessageReview
        heading="일기 수정 내용을 확인해 주세요"
        confirmLabel="가림 확인"
        key={prompt.initial.parts
          .map((part) => (part.kind === 'mask' ? part.id : ''))
          .join('/')}
        initialParts={prompt.initial.parts}
        initialItems={prompt.initial.items}
        onCancel={cancel}
        onConfirm={prompt.accept}
      />
    ) : prompt?.kind === 'person' ? (
      <WhoCheckSheet
        visible
        who={prompt.who}
        choice={choice}
        onChoice={setChoice}
        onCancel={cancel}
        onConfirm={() => {
          if (choice) prompt.accept(choice);
        }}
      />
    ) : null;
  const beginDispatch = useCallback(
    (attempt: DiaryEditDispatch) => startDiaryEditDispatch(attempt),
    [],
  );
  return { review, beginDispatch, dialog };
}
