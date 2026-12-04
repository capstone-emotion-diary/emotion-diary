import { useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import AlertIcon from '../assets/icons/alert.svg';
import InfoIcon from '../assets/icons/info.svg';
import PencilIcon from '../assets/icons/pencil.svg';
import { DiarySourceReview } from '../diary/DiarySourceReview';
import { Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { diaryStatusInfo } from '../components/DiaryCard';
import { TopBar } from '../components/TopBar';
import {
  diaryTitle,
  restoredNotice,
  sameDay,
  splitRestored,
  type DiaryEntry,
} from '../diary/types';
import { keepAll, noWebOutline } from '../theme/text';
import { colors, maskColors, radius, typography } from '../theme/tokens';

type DiaryDetailScreenProps = {
  entry: DiaryEntry;
  onBack: () => void;
  // 서버와 연결되면 넘긴다. 없으면 확정 버튼은 "준비 중"으로 누를 수 없다.
  onConfirm?: (body: string) => void;
  busy?: boolean;
  error?: string;
  pendingClose?: boolean;
};

// 05 일기 초안·확정 (F4).
// - 초안: 본문을 누르면 입력칸으로 바뀌어 고칠 수 있다(화면 상태에만 남음).
// - 다시 확정 필요: 경고 줄과 "다시 확정" 버튼, 본문은 읽기 전용.
// - 확정됨: 읽기 전용, 아래 버튼 없음.
export function DiaryDetailScreen({
  entry,
  onBack,
  onConfirm,
  busy = false,
  error,
  pendingClose = false,
}: DiaryDetailScreenProps) {
  const [body, setBody] = useState(entry.body);
  const [editing, setEditing] = useState(false);
  const [checkedId, setCheckedId] = useState<string>();
  const review = entry.status === 'draft' ? entry.sourceReview : undefined;
  // 입력칸이 글 길이에 맞춰 늘어나게 높이를 기억한다.
  const [inputHeight, setInputHeight] = useState(0);
  const editable = entry.status === 'draft' && !busy;
  // 고친 뒤에는 밑줄 위치가 맞지 않으므로 밑줄을 그리지 않는다.
  const restored = body === entry.body ? entry.restored : [];
  const status = diaryStatusInfo[entry.status];
  const when = sameDay(entry.date, new Date()) ? '오늘' : '그날';
  const d = entry.date;

  return (
    // 아래쪽 안전 영역은 하단 탭 바가 맡는다.
    <SafeAreaView style={styles.screen} edges={['top']}>
      <TopBar
        title={`${d.getMonth() + 1}월 ${d.getDate()}일 일기`}
        onBack={onBack}
      />
      <ScrollView
        style={styles.flex}
        contentContainerStyle={styles.content}
        keyboardShouldPersistTaps="handled"
      >
        <View style={styles.meta}>
          <Badge tone={status.tone} label={status.label} />
          <Text style={[typography.caption, styles.metaText]}>
            {when} 대화의 내 발언 {entry.sourceCount}개로 만들었어요
          </Text>
        </View>

        {entry.status === 'stale' && (
          <View style={styles.stale}>
            <AlertIcon width={16} height={16} color={colors.statusWarning} />
            <Text style={[typography.caption, styles.staleText]}>
              확정 뒤 대화가 바뀌어 지금은 기억에 쓰이지 않아요.{'\n'}
              바뀐 대화로 다시 확정해 주세요.
            </Text>
          </View>
        )}

        <View style={[styles.editor, editable && styles.editorActive]}>
          <Text style={[typography.titleMedium, styles.primary]}>
            {diaryTitle(entry)}
          </Text>
          <View style={styles.divider} />
          {editing ? (
            <TextInput
              autoFocus
              multiline
              accessibilityLabel="일기 본문"
              value={body}
              onChangeText={setBody}
              onBlur={() => setEditing(false)}
              onContentSizeChange={(e) =>
                setInputHeight(e.nativeEvent.contentSize.height)
              }
              style={[
                typography.bodyLarge,
                styles.primary,
                styles.input,
                keepAll,
                noWebOutline,
                inputHeight > 0 && { height: inputHeight },
              ]}
            />
          ) : (
            <Pressable
              accessibilityRole={editable ? 'button' : 'text'}
              accessibilityHint={editable ? '눌러서 고치기' : undefined}
              disabled={!editable}
              onPress={() => setEditing(true)}
            >
              <Text
                lineBreakStrategyIOS="hangul-word"
                style={[typography.bodyLarge, styles.primary, keepAll]}
              >
                {splitRestored(body, restored).map((part, i) =>
                  part.span ? (
                    <Text
                      key={i}
                      style={[
                        styles.restored,
                        { color: maskColors[part.span.type].fg },
                      ]}
                    >
                      {part.text}
                    </Text>
                  ) : (
                    part.text
                  ),
                )}
              </Text>
            </Pressable>
          )}
          {editable && (
            <View style={styles.hint}>
              <PencilIcon width={14} height={14} color={colors.textTertiary} />
              <Text style={[typography.caption, styles.tertiary]}>
                {editing
                  ? '다 고쳤으면 바깥을 누르세요'
                  : '눌러서 바로 고칠 수 있어요'}
              </Text>
            </View>
          )}
        </View>

        {review && (
          <DiarySourceReview
            key={review.draftId}
            sessionId={entry.id}
            review={review}
            checked={checkedId === review.draftId}
            onCheck={() => setCheckedId(review.draftId)}
          />
        )}
        <View style={styles.info}>
          <InfoIcon width={18} height={18} color={colors.brandOnContainer} />
          <Text style={[typography.bodyMedium, styles.infoText]}>
            {restoredNotice(restored)}
          </Text>
        </View>
      </ScrollView>

      {(entry.status !== 'confirmed' || pendingClose || error) && (
        <View style={styles.actions}>
          {error && (
            <Text accessibilityRole="alert" style={typography.bodyMedium}>
              {error}
            </Text>
          )}
          {!onConfirm && (
            <View style={styles.pending}>
              <Badge tone="neutral" label="준비 중" />
              <Text style={[typography.caption, styles.tertiary]}>
                서버와 연결되면 확정할 수 있어요
              </Text>
            </View>
          )}
          <Button
            fullWidth
            label={
              busy
                ? '저장 중…'
                : pendingClose
                  ? '대화 마치기'
                  : entry.status === 'stale'
                    ? '다시 확정'
                    : '일기 확정'
            }
            disabled={
              !onConfirm ||
              busy ||
              !body.trim() ||
              (review !== undefined && checkedId !== review.draftId)
            }
            onPress={() => onConfirm?.(body)}
          />
        </View>
      )}
    </SafeAreaView>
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
    gap: 12,
    paddingHorizontal: 16,
    paddingVertical: 12,
  },
  meta: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  metaText: {
    flex: 1,
    color: colors.textSecondary,
  },
  stale: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: radius.r12,
    backgroundColor: colors.statusWarningContainer,
  },
  staleText: {
    flex: 1,
    color: colors.statusWarning,
  },
  editor: {
    gap: 12,
    padding: 16,
    borderRadius: radius.r16,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  editorActive: {
    borderWidth: 1.5,
    borderColor: colors.brandPrimary,
  },
  divider: {
    height: 1,
    backgroundColor: colors.borderDefault,
  },
  input: {
    padding: 0,
    textAlignVertical: 'top',
    minHeight: 120,
  },
  restored: {
    textDecorationLine: 'underline',
  },
  hint: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  info: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 10,
    padding: 14,
    borderRadius: radius.r12,
    backgroundColor: colors.brandPrimaryContainer,
  },
  infoText: {
    flex: 1,
    color: colors.brandOnContainer,
  },
  actions: {
    gap: 8,
    paddingHorizontal: 16,
    paddingVertical: 12,
    borderTopWidth: 1,
    borderTopColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
  },
  pending: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
  },
  primary: {
    color: colors.textPrimary,
  },
  tertiary: {
    color: colors.textTertiary,
  },
});
