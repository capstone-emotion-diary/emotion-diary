import { Fragment } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import type { WordSelection } from '../conversation/review';
import type { ReceiptPart } from '../conversation/receiptParts';
import type { MaskedPart } from '../conversation/sendCheck';
import { colors, radius, typography } from '../theme/tokens';
import { MaskCover } from './MaskCover';
import { MaskSuggestion } from './MaskSuggestion';
import { MaskTap } from './MaskTap';

type MaskedTextProps = {
  parts: (MaskedPart | ReceiptPart)[];
  // tap: 03처럼 가린 부분을 눌러 서버 값·원문을 본다. 없으면 MaskCover로 그린다.
  tap?: boolean;
  // 02-1: 가린 표시를 눌러 풀기, 후보를 눌러 가리기, 단어를 길게 눌러 가리기.
  onPressMask?: (id: string) => void;
  onPressSuggestion?: (id: string) => void;
  onLongPressWord?: (selection: WordSelection) => void;
};

// 가린 문장 상자. Figma "Masked text": 회색 상자 안에 글자와 가림 표시를 줄바꿈하며 늘어놓는다.
export function MaskedText({
  parts,
  tap = false,
  onPressMask,
  onPressSuggestion,
  onLongPressWord,
}: MaskedTextProps) {
  return (
    <View style={styles.box}>
      {parts.map((part, i) => {
        if (part.kind === 'change') {
          const sent = part.after.trim();
          if (!sent)
            return part.after ? (
              <Text key={i} style={typography.bodyLarge}>
                {part.after}
              </Text>
            ) : null;
          const start = part.after.indexOf(sent);
          const trailing = part.after.slice(start + sent.length);
          return (
            <Fragment key={i}>
              {start > 0 && (
                <Text style={typography.bodyLarge}>
                  {part.after.slice(0, start)}
                </Text>
              )}
              <MaskTap
                type="ABSTRACTION"
                label="문장 추상화"
                sent={sent}
                original={
                  part.before.trim() || (part.before ? '공백' : '표현 없음')
                }
              />
              {!!trailing && (
                <Text style={typography.bodyLarge}>{trailing}</Text>
              )}
            </Fragment>
          );
        }
        if (part.kind === 'mask') {
          if (tap)
            return (
              <MaskTap
                key={part.id}
                label={part.label}
                type={part.type}
                sent={part.sent}
                original={part.original}
              />
            );
          return (
            <Pressable
              key={part.id}
              accessibilityRole={
                onPressMask && part.type !== 'SENSITIVE' ? 'button' : undefined
              }
              accessibilityHint={
                onPressMask && part.type !== 'SENSITIVE'
                  ? '눌러서 가림 풀기'
                  : undefined
              }
              disabled={!onPressMask || part.type === 'SENSITIVE'}
              onPress={() => onPressMask?.(part.id)}
            >
              <MaskCover label={part.label} type={part.type} />
            </Pressable>
          );
        }
        if (part.kind === 'suggestion')
          return (
            <MaskSuggestion
              key={part.id}
              label={part.text}
              onPress={onPressSuggestion && (() => onPressSuggestion(part.id))}
            />
          );
        // 글자는 단어 단위로 나눠 줄바꿈되게 한다(단어 중간에서 끊기지 않음).
        return Array.from(
          part.text.matchAll(/\S+|\s+/gu),
          ({ 0: word, index: start }) => {
            const key = `${i}-${start}`;
            const content = (
              <Text style={[typography.bodyLarge, styles.word]}>{word}</Text>
            );
            if (!onLongPressWord || !/\S/u.test(word))
              return (
                <Text key={key} style={[typography.bodyLarge, styles.word]}>
                  {word}
                </Text>
              );
            const select = () =>
              onLongPressWord({
                partIndex: i,
                start,
                end: start + word.length,
              });
            return (
              <Pressable
                key={key}
                accessibilityRole="button"
                accessibilityLabel={word}
                accessibilityHint="길게 눌러 가리기"
                onLongPress={select}
                accessibilityActions={[{ name: 'activate' }]}
                onAccessibilityAction={select}
              >
                {content}
              </Pressable>
            );
          },
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  box: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    rowGap: 6,
    columnGap: 3,
    padding: 14,
    borderRadius: radius.r12,
    backgroundColor: colors.bgSubtle,
  },
  word: {
    color: colors.textPrimary,
  },
});
