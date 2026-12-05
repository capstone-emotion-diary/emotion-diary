import { Fragment, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import InfoIcon from '../assets/icons/info.svg';
import LockIcon from '../assets/icons/lock.svg';
import { Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { MaskCover } from '../components/MaskCover';
import { TopBar } from '../components/TopBar';
import { BottomSheet } from '../components/BottomSheet';
import type {
  DirectoryEntry,
  DirectoryDecision,
} from '../../modules/local-identity/people';
import {
  linkQuestion,
  maskLabel,
  maskType,
  type PeopleEntity,
} from '../people/labels';
import { colors, radius, typography } from '../theme/tokens';

type PeopleScreenProps = {
  entities: (PeopleEntity | DirectoryEntry)[];
  links?: (import('../../modules/local-identity/pipeline-types').PersonLink & {
    requestId: string;
  })[];
  notice?: string;
  busy?: boolean;
  onReview?: (id: string, decision: DirectoryDecision) => Promise<void>;
  onSettings: () => void;
  // 개발 빌드에서만 넘긴다. 빈 상태에 "예시 보기"·예시 화면에 "예시 닫기"를 보여준다.
  devSample?: { showing: boolean; toggle: () => void };
};

// 07 인물 목록 (F6). 대응표는 폰에서만 보여주고, 서버에는 가림 표시만 간다.
// 줄을 눌러 들어갈 상세 화면이 아직 없어서 화살표(>)는 그리지 않는다.
export function PeopleScreen({
  entities,
  links = [],
  onSettings,
  devSample,
  notice,
  busy,
  onReview,
}: PeopleScreenProps) {
  const [splitId, setSplitId] = useState<string>();
  const selected = entities.find((e) => e.id === splitId);
  const pending = entities.filter((e) => e.status === 'provisional');
  const people = entities.filter(
    (e) => e.status === 'confirmed' && e.type === 'PERSON',
  );
  const others = entities.filter(
    (e) => e.status === 'confirmed' && e.type !== 'PERSON',
  );

  return (
    // 아래쪽 안전 영역은 하단 탭 바가 맡는다.
    <SafeAreaView style={styles.screen} edges={['top']}>
      <TopBar title="인물" onSettings={onSettings} />
      <ScrollView style={styles.flex} contentContainerStyle={styles.content}>
        {notice && (
          <Text accessibilityRole="alert" style={typography.bodyMedium}>
            {notice}
          </Text>
        )}
        <View style={styles.localOnly}>
          <LockIcon width={16} height={16} color={colors.textSecondary} />
          <Text style={[typography.caption, styles.localOnlyText]}>
            이 목록은 폰에서만 보여요. 서버에는 이름 대신{'\n'}가림 표시만 가요.
          </Text>
        </View>

        {links.map((link) => (
          <View
            key={[link.requestId, link.left, link.right].join('/')}
            style={styles.section}
          >
            <Text style={typography.bodyStrong}>같은 사람으로 연결한 기억</Text>
            <Text style={typography.bodyMedium}>{link.evidence}</Text>
            <Button
              label="이 연결 해제"
              disabled={busy || !onReview}
              onPress={() =>
                void onReview?.(link.left, {
                  action: 'unlink',
                  requestId: link.requestId,
                  right: link.right,
                })
              }
            />
          </View>
        ))}
        {entities.length === 0 ? (
          <View style={styles.empty}>
            <Text style={[typography.bodyLarge, styles.primary]}>
              아직 저장된 인물이 없어요
            </Text>
            <Text style={[typography.bodyMedium, styles.emptyText]}>
              대화에서 이름이나 연락처를 가리면{'\n'}여기에 모여요.
            </Text>
          </View>
        ) : (
          <>
            {pending.length > 0 && (
              <>
                <View style={[styles.section, styles.sectionRow]}>
                  <Text style={[typography.captionStrong, styles.secondary]}>
                    확인이 필요해요 · {pending.length}
                  </Text>
                </View>
                {pending.map((entity) => (
                  <PendingCard
                    key={entity.id}
                    entity={entity}
                    onConfirm={
                      !busy &&
                      onReview &&
                      'editable' in entity &&
                      entity.editable
                        ? () => void onReview(entity.id, { action: 'confirm' })
                        : undefined
                    }
                    onSplit={
                      !busy &&
                      onReview &&
                      'mentions' in entity &&
                      entity.editable &&
                      entity.mentions.length > 1 &&
                      (entity.type === 'PERSON' ||
                        entity.type === 'ORGANIZATION')
                        ? () => setSplitId(entity.id)
                        : undefined
                    }
                  />
                ))}
              </>
            )}
            {people.length > 0 && (
              <>
                <Text
                  style={[
                    typography.captionStrong,
                    styles.section,
                    styles.secondary,
                  ]}
                >
                  사람
                </Text>
                <EntityList entities={people} />
              </>
            )}
            {others.length > 0 && (
              <>
                <Text
                  style={[
                    typography.captionStrong,
                    styles.section,
                    styles.secondary,
                  ]}
                >
                  기관·연락처·주소
                </Text>
                <EntityList entities={others} />
              </>
            )}
          </>
        )}

        <View style={styles.note}>
          <InfoIcon width={16} height={16} color={colors.textPrimary} />
          <Text style={[typography.caption, styles.noteText]}>
            민감정보(건강·종교 등)는 이 목록에 모으지 않아요. 메시지마다 바꾼
            표현만 그 메시지와 함께 이 폰에 남아요.
          </Text>
        </View>

        {devSample && (
          <Pressable
            accessibilityRole="button"
            onPress={devSample.toggle}
            style={styles.devToggle}
          >
            <Text style={[typography.caption, styles.tertiary]}>
              {devSample.showing
                ? '개발용 예시 닫기'
                : '개발용 예시 보기 (Figma 가상 예시)'}
            </Text>
          </Pressable>
        )}
      </ScrollView>
      {selected && 'mentions' in selected && onReview && (
        <BottomSheet visible onClose={() => setSplitId(undefined)}>
          <Text accessibilityRole="header" style={typography.titleMedium}>
            다른 사람이나 기관을 가리킨 문장을 골라 주세요
          </Text>
          <Text style={typography.bodyMedium}>
            고른 언급을 다음 대화부터 별도 대상으로 구분해요. 전에 보낸 문장과
            일기의 가림 표시는 그대로 보관해요.
          </Text>
          <ScrollView style={{ maxHeight: 300 }}>
            {selected.mentions.map((mention, i) => (
              <Button
                key={mention.requestId + ':' + mention.mentionId}
                fullWidth
                variant="secondary"
                label={`${i + 1}. ${mention.context || mention.surface}`}
                onPress={() => {
                  setSplitId(undefined);
                  void onReview(selected.id, {
                    action: 'split',
                    requestId: mention.requestId,
                    mentionId: mention.mentionId,
                  });
                }}
              />
            ))}
          </ScrollView>
        </BottomSheet>
      )}
    </SafeAreaView>
  );
}

function Avatar({ name, muted }: { name: string; muted?: boolean }) {
  return (
    <View style={[styles.avatar, muted ? styles.avatarMuted : styles.avatarOn]}>
      <Text
        style={[
          typography.bodyStrong,
          { color: muted ? colors.textSecondary : colors.brandOnContainer },
        ]}
      >
        {Array.from(name)[0]}
      </Text>
    </View>
  );
}

function MaskLine({ entity }: { entity: PeopleEntity }) {
  return (
    <View style={styles.maskLine}>
      <MaskCover
        label={maskLabel(entity.type, entity.token)}
        type={maskType(entity.type)}
      />
      {entity.aliases.length > 0 && (
        <Text
          numberOfLines={1}
          style={[typography.caption, styles.secondary, styles.shrink]}
        >
          별칭 · {entity.aliases.join(', ')}
        </Text>
      )}
    </View>
  );
}

function PendingCard({
  entity,
  onConfirm,
  onSplit,
}: {
  entity: PeopleEntity;
  onConfirm?: () => void;
  onSplit?: () => void;
}) {
  return (
    <View style={styles.pending}>
      <View style={styles.row}>
        {entity.type === 'PERSON' && <Avatar name={entity.name} muted />}
        <View style={styles.rowBody}>
          <View style={styles.nameLine}>
            <Text
              numberOfLines={1}
              style={[typography.titleSmall, styles.primary, styles.shrink]}
            >
              {entity.name}
            </Text>
            <Badge tone="warning" label="자동 판단" />
          </View>
          <MaskLine entity={entity} />
        </View>
      </View>
      <Text style={[typography.bodyMedium, styles.secondary]}>
        {linkQuestion(entity)}
      </Text>
      <View style={styles.actions}>
        <Button
          disabled={!onSplit}
          onPress={onSplit}
          variant="secondary"
          label="아니에요, 나누기"
          style={styles.action}
        />
        <Button
          disabled={!onConfirm}
          onPress={onConfirm}
          variant="tonal"
          label="맞아요"
          style={styles.action}
        />
      </View>
    </View>
  );
}

function EntityList({ entities }: { entities: PeopleEntity[] }) {
  return (
    <View style={styles.list}>
      {entities.map((entity, i) => (
        <Fragment key={entity.id}>
          {i > 0 && <View style={styles.divider} />}
          <View style={[styles.row, styles.listRow]}>
            {entity.type === 'PERSON' && <Avatar name={entity.name} />}
            <View style={styles.rowBody}>
              <View style={styles.nameLine}>
                <Text
                  numberOfLines={1}
                  style={[typography.bodyStrong, styles.primary, styles.shrink]}
                >
                  {entity.name}
                </Text>
                {entity.type === 'PERSON' && (
                  <Badge tone="success" label="확인됨" />
                )}
              </View>
              <MaskLine entity={entity} />
            </View>
          </View>
        </Fragment>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: colors.bgCanvas,
  },
  flex: {
    flex: 1,
  },
  content: {
    flexGrow: 1,
    gap: 10,
    paddingHorizontal: 16,
    paddingVertical: 12,
  },
  localOnly: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: radius.r12,
    backgroundColor: colors.bgSubtle,
  },
  localOnlyText: {
    flex: 1,
    color: colors.textSecondary,
  },
  section: {
    paddingTop: 6,
  },
  sectionRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  pending: {
    gap: 12,
    padding: 16,
    borderRadius: radius.r16,
    borderWidth: 1,
    borderColor: colors.statusWarning,
    backgroundColor: colors.bgSurface,
  },
  list: {
    borderRadius: radius.r16,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
    overflow: 'hidden',
  },
  divider: {
    height: 1,
    backgroundColor: colors.borderDefault,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
  },
  listRow: {
    paddingHorizontal: 16,
    paddingVertical: 12,
  },
  rowBody: {
    flex: 1,
    gap: 4,
  },
  nameLine: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  maskLine: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  avatar: {
    width: 40,
    height: 40,
    borderRadius: radius.full,
    alignItems: 'center',
    justifyContent: 'center',
  },
  avatarMuted: {
    backgroundColor: colors.bgSubtle,
  },
  avatarOn: {
    backgroundColor: colors.brandPrimaryContainer,
  },
  actions: {
    flexDirection: 'row',
    gap: 8,
  },
  action: {
    flex: 1,
    height: 40,
  },
  note: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 8,
  },
  noteText: {
    flex: 1,
    color: colors.textSecondary,
  },
  empty: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    paddingVertical: 48,
  },
  emptyText: {
    color: colors.textSecondary,
    textAlign: 'center',
  },
  devToggle: {
    alignSelf: 'center',
    paddingVertical: 8,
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
  shrink: {
    flexShrink: 1,
  },
});
