import type { FC } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import type { SvgProps } from 'react-native-svg';

import UserPlusIcon from '../assets/icons/user-plus.svg';
import XIcon from '../assets/icons/x.svg';
import {
  quoted,
  sameChoice,
  type WhoCandidate,
  type WhoCheck,
  type WhoChoice,
} from '../conversation/sendCheck';
import { keepAll } from '../theme/text';
import { colors, radius, typography } from '../theme/tokens';
import { Badge } from './Badge';
import { BottomSheet } from './BottomSheet';
import { Button } from './Button';

type WhoCheckSheetProps = {
  visible: boolean;
  who: WhoCheck;
  organization?: boolean;
  allowNotName?: boolean;
  choice?: WhoChoice;
  onChoice: (choice: WhoChoice) => void;
  onCancel: () => void;
  onConfirm: () => void;
};

// 02 인물 확인 (F2) 단독 시트. 보내기 전 확인 설정이 "자동"일 때 같은 이름만 따로 묻는다.
// 02-1의 "누구인지 확인" 블록과 같은 값(WhoChoice)을 고른다.
export function WhoCheckSheet({
  visible,
  who,
  organization = false,
  allowNotName = true,
  choice,
  onChoice,
  onCancel,
  onConfirm,
}: WhoCheckSheetProps) {
  return (
    <BottomSheet visible={visible} onClose={onCancel}>
      <View style={styles.head}>
        <Text
          accessibilityRole="header"
          style={[typography.titleMedium, styles.primary]}
        >
          {quoted(who.surface, '은', '는')} 누구인가요?
        </Text>
        <Text style={[typography.bodyMedium, styles.secondary, keepAll]}>
          {organization
            ? '어느 기관을 말하는지 확인해 주세요. 고른 결과는 이 폰에만 저장돼요.'
            : '어느 사람을 말하는지 확인해 주세요. 고른 결과는 이 폰에만 저장돼요.'}
        </Text>
      </View>
      <View style={styles.quote}>
        <Text style={[typography.bodyMedium, styles.secondary, keepAll]}>
          “{who.quote}”
        </Text>
      </View>
      <View accessibilityRole="radiogroup" style={styles.options}>
        {who.candidates.map((c) => (
          <Candidate
            key={c.entityId}
            candidate={c}
            selected={sameChoice(choice, {
              kind: 'existing',
              entityId: c.entityId,
            })}
            onPress={() => onChoice({ kind: 'existing', entityId: c.entityId })}
          />
        ))}
        <Option
          Icon={UserPlusIcon}
          label={organization ? '새로운 기관이에요' : '새로운 사람이에요'}
          selected={choice?.kind === 'new'}
          onPress={() => onChoice({ kind: 'new' })}
        />
        {allowNotName && (
          <Option
            Icon={XIcon}
            label="사람 이름이 아니에요"
            muted
            selected={choice?.kind === 'not_name'}
            onPress={() => onChoice({ kind: 'not_name' })}
          />
        )}
      </View>
      <Text style={[typography.caption, styles.tertiary, keepAll]}>
        {organization
          ? '후보는 최대 5곳까지 보여요. 확인 전에는 메시지를 보내지 않아요.'
          : '후보는 최대 5명까지 보여요. 확인 전에는 메시지를 보내지 않아요.'}
      </Text>
      <Button
        fullWidth
        label={allowNotName ? '확인하고 보내기' : '선택 확인'}
        disabled={!choice}
        onPress={onConfirm}
      />
    </BottomSheet>
  );
}

export function Candidate({
  candidate,
  selected,
  onPress,
}: {
  candidate: WhoCandidate;
  selected: boolean;
  onPress: () => void;
}) {
  const seen = candidate.lastSeen;
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityState={{ checked: selected }}
      onPress={onPress}
      style={[styles.card, selected ? styles.cardOn : styles.cardOff]}
    >
      <View
        style={[styles.avatar, selected ? styles.avatarOn : styles.avatarOff]}
      >
        <Text
          style={[
            typography.bodyStrong,
            { color: selected ? colors.textOnPrimary : colors.textSecondary },
          ]}
        >
          {Array.from(candidate.name)[0]}
        </Text>
      </View>
      <View style={styles.cardBody}>
        <View style={styles.nameRow}>
          <Text style={[typography.titleSmall, styles.primary]}>
            {candidate.name}
          </Text>
          {candidate.confirmed && <Badge tone="success" label="확인됨" />}
        </View>
        {candidate.aliases.length > 0 && (
          <Text style={[typography.caption, styles.secondary]}>
            별칭 · {candidate.aliases.join(', ')}
          </Text>
        )}
        {seen && (
          <Text style={[typography.caption, styles.tertiary]}>
            최근 대화 {seen.getMonth() + 1}월 {seen.getDate()}일
          </Text>
        )}
      </View>
      <Radio selected={selected} />
    </Pressable>
  );
}

function Option({
  Icon,
  label,
  muted = false,
  selected,
  onPress,
}: {
  Icon: FC<SvgProps>;
  label: string;
  muted?: boolean;
  selected: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityState={{ checked: selected }}
      onPress={onPress}
      style={[styles.option, selected ? styles.cardOn : styles.cardOff]}
    >
      <Icon
        width={20}
        height={20}
        color={muted ? colors.textSecondary : colors.textPrimary}
      />
      <Text
        style={[
          typography.bodyStrong,
          styles.flex,
          muted ? styles.secondary : styles.primary,
        ]}
      >
        {label}
      </Text>
    </Pressable>
  );
}

function Radio({ selected }: { selected: boolean }) {
  return (
    <View style={[styles.radio, selected ? styles.radioOn : styles.radioOff]}>
      {selected && <View style={styles.radioDot} />}
    </View>
  );
}

const styles = StyleSheet.create({
  head: {
    gap: 6,
  },
  quote: {
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: radius.r12,
    backgroundColor: colors.bgSubtle,
  },
  options: {
    gap: 12,
  },
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    padding: 14,
    borderRadius: radius.r16,
  },
  cardOn: {
    borderWidth: 1.5,
    borderColor: colors.brandPrimary,
    backgroundColor: colors.brandPrimaryContainer,
  },
  cardOff: {
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  avatar: {
    width: 40,
    height: 40,
    borderRadius: radius.full,
    alignItems: 'center',
    justifyContent: 'center',
  },
  avatarOn: {
    backgroundColor: colors.brandPrimary,
  },
  avatarOff: {
    backgroundColor: colors.bgSubtle,
  },
  cardBody: {
    flex: 1,
    gap: 2,
  },
  nameRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  option: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingHorizontal: 14,
    paddingVertical: 12,
    borderRadius: radius.r16,
  },
  radio: {
    width: 20,
    height: 20,
    borderRadius: radius.full,
    alignItems: 'center',
    justifyContent: 'center',
  },
  radioOn: {
    borderWidth: 2,
    borderColor: colors.brandPrimary,
    backgroundColor: colors.bgSurface,
  },
  radioOff: {
    borderWidth: 1.5,
    borderColor: colors.borderStrong,
  },
  radioDot: {
    width: 10,
    height: 10,
    borderRadius: radius.full,
    backgroundColor: colors.brandPrimary,
  },
  flex: {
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
