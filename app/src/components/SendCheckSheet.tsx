import { StyleSheet, Text, View } from 'react-native';

import type { WordSelection } from '../conversation/review';
import ShieldIcon from '../assets/icons/shield.svg';
import {
  quoted,
  sameChoice,
  type MaskedPart,
  type MaskItem,
  type WhoCheck,
  type WhoChoice,
} from '../conversation/sendCheck';
import { keepAll } from '../theme/text';
import { colors, radius, typography } from '../theme/tokens';
import { BottomSheet } from './BottomSheet';
import { Button } from './Button';
import { Candidate } from './WhoCheckSheet';
import { ChoicePill } from './ChoicePill';
import { MaskedText } from './MaskedText';
import { MaskItemList } from './MaskItemList';

type SendCheckSheetProps = {
  heading?: string;
  confirmLabel?: string;
  visible: boolean;
  detectionFailed?: boolean;
  parts: MaskedPart[];
  items: MaskItem[];
  // 같은 이름 후보가 있을 때만 "누구인지 확인" 블록이 보인다.
  who?: WhoCheck;
  whoChoice?: WhoChoice;
  onWhoChoice: (choice: WhoChoice) => void;
  // 가린 표시 풀기(사람·주소 등), 민감정보 표현 바꾸기
  onRelease: (id: string) => void;
  onChangeSensitive: (id: string) => void;
  // 놓친 후보·단어를 가리기(02-2 종류 선택을 연다)
  onMaskSuggestion: (id: string) => void;
  onMaskWord: (selection: WordSelection) => void;
  onCancel: () => void;
  onSend: () => void;
};

// 02-1 보내기 전 확인 (F2·F3). 가린 문장을 보여 주고, 사람이 고친 뒤 보낸다.
export function SendCheckSheet({
  heading = '보내기 전에 확인해 주세요',
  confirmLabel = '이대로 보내기',
  visible,
  detectionFailed,
  parts,
  items,
  who,
  whoChoice,
  onWhoChoice,
  onRelease,
  onChangeSensitive,
  onMaskSuggestion,
  onMaskWord,
  onCancel,
  onSend,
}: SendCheckSheetProps) {
  const suggestions = parts.flatMap((p) =>
    p.kind === 'suggestion' ? [{ id: p.id, text: p.text }] : [],
  );
  return (
    <BottomSheet visible={visible} onClose={onCancel}>
      <View style={styles.titleRow}>
        <ShieldIcon width={22} height={22} color={colors.textPrimary} />
        <Text
          accessibilityRole="header"
          style={[typography.titleMedium, styles.primary]}
        >
          {heading}
        </Text>
      </View>
      <Text style={[typography.bodyMedium, styles.secondary, keepAll]}>
        보낼 문장을 확인해 주세요. 놓친 단어는 길게 눌러 가리고, 잘못 찾은
        이름은 눌러서 풀 수 있어요.
      </Text>
      {parts.some(
        (part) => part.kind === 'mask' && part.sensitiveMode === 'notify',
      ) && (
        <Text
          accessibilityRole="alert"
          style={[typography.bodyStrong, styles.primary]}
        >
          ‘확인 후 원문 보내기’를 선택한 민감표현은 그대로 서버에 전송돼요. 아래
          문장을 확인해 주세요.
        </Text>
      )}
      {detectionFailed && (
        <Text
          accessibilityRole="alert"
          style={[typography.bodyMedium, styles.primary]}
        >
          자동 확인을 마치지 못했어요. 가릴 내용을 직접 확인해 주세요.
        </Text>
      )}
      <MaskedText
        parts={parts}
        onPressMask={onRelease}
        onPressSuggestion={onMaskSuggestion}
        onLongPressWord={onMaskWord}
      />
      {who && (
        <View style={styles.who}>
          <View style={styles.whoHead}>
            <Text style={[typography.bodyStrong, styles.primary]}>
              {quoted(who.surface, '은', '는')} 누구인가요?
            </Text>
            <Text style={[typography.caption, styles.tertiary]}>
              같은 이름이 {who.candidates.length}명 있어요
            </Text>
          </View>
          <View accessibilityRole="radiogroup" style={styles.choices}>
            {who.candidates.map((candidate) => (
              <Candidate
                key={candidate.entityId}
                candidate={candidate}
                selected={sameChoice(whoChoice, {
                  kind: 'existing',
                  entityId: candidate.entityId,
                })}
                onPress={() =>
                  onWhoChoice({
                    kind: 'existing',
                    entityId: candidate.entityId,
                  })
                }
              />
            ))}
            <View style={styles.choicePills}>
              <ChoicePill
                label="새 사람"
                selected={whoChoice?.kind === 'new'}
                onPress={() => onWhoChoice({ kind: 'new' })}
              />
              {!who.requiresAliasReview && (
                <ChoicePill
                  label="이름 아님"
                  selected={whoChoice?.kind === 'not_name'}
                  onPress={() => onWhoChoice({ kind: 'not_name' })}
                />
              )}
            </View>
          </View>
        </View>
      )}
      <Text style={[typography.captionStrong, styles.secondary]}>
        가릴 항목
      </Text>
      <MaskItemList
        items={items}
        action={{
          label: (item) =>
            parts.some(
              (part) =>
                part.kind === 'mask' &&
                part.id === item.id &&
                part.sensitiveMode,
            )
              ? undefined
              : item.type === 'SENSITIVE'
                ? '바꾸기'
                : '풀기',
          onPress: (id) => {
            const item = items.find((i) => i.id === id);
            if (item?.type === 'SENSITIVE') onChangeSensitive(id);
            else onRelease(id);
          },
        }}
        suggestions={suggestions}
        onMaskSuggestion={onMaskSuggestion}
      />
      <View style={styles.actions}>
        <Button
          variant="secondary"
          label="취소"
          onPress={onCancel}
          style={styles.cancel}
        />
        <Button
          label={confirmLabel}
          // 누구인지 확인이 있으면 고른 뒤에 보낼 수 있다.
          disabled={!!who && !whoChoice}
          onPress={onSend}
          style={styles.send}
        />
      </View>
    </BottomSheet>
  );
}

const styles = StyleSheet.create({
  titleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  who: {
    gap: 8,
    padding: 12,
    borderRadius: radius.r12,
    borderWidth: 1,
    borderColor: colors.borderDefault,
  },
  whoHead: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 6,
  },
  choices: { gap: 6 },
  choicePills: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
  actions: {
    flexDirection: 'row',
    gap: 8,
  },
  cancel: {
    width: 104,
  },
  send: {
    flex: 1,
  },
  primary: {
    color: colors.textPrimary,
  },
  secondary: {
    color: colors.textSecondary,
  },
  tertiary: {
    color: colors.textTertiary,
  },
});
