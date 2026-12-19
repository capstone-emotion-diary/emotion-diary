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
import { MoodEditor } from '../diary/MoodViews';
import type { DiaryMood } from '../diary/mood';
import { MemorySheet } from '../components/MemorySheet';
import { BottomSheet } from '../components/BottomSheet';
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
  onConfirm?: (body: string) => void;
  busy?: boolean;
  error?: string;
  imported?: boolean;
  pendingClose?: boolean;
  staleDraft?: boolean;
  onReloadDraft?: () => Promise<void>;
  syncMasked?: boolean;
  archiveRevision?: number;
  manageMemory?: boolean;
  onMoodSave?: (mood: DiaryMood | null, revision: number) => Promise<void>;
  onArchiveUpdate?: (
    change: { title: string; body: string },
    revision: number,
  ) => Promise<void>;
  onArchiveDelete?: (revision: number) => Promise<void>;
};

// 05 일기 초안·확정 (F4).
// - 초안: 본문을 누르면 입력칸으로 바뀌고 확정할 때 수정 내용도 보낸다.
// - 다시 확정 필요: 경고 줄과 "다시 확정" 버튼, 본문은 읽기 전용.
// - 확정됨: 읽기 전용, 아래 버튼 없음.
export function DiaryDetailScreen({
  entry,
  onBack,
  onConfirm,
  busy = false,
  error,
  imported = false,
  pendingClose = false,
  staleDraft = false,
  onReloadDraft,
  syncMasked = false,
  archiveRevision,
  manageMemory = false,
  onMoodSave,
  onArchiveUpdate,
  onArchiveDelete,
}: DiaryDetailScreenProps) {
  const [archiveDraft, setArchiveDraft] = useState<{
    title: string;
    body: string;
    revision: number;
  }>();
  const [memoryOpen, setMemoryOpen] = useState(false);
  const [showMasked, setShowMasked] = useState(false);
  const [deleteRevision, setDeleteRevision] = useState<number>();
  const [editedBody, setEditedBody] = useState<string>();
  const [editing, setEditing] = useState(false);
  const [checkedId, setCheckedId] = useState<string>();
  const review = entry.status === 'draft' ? entry.sourceReview : undefined;
  const reviewVersion =
    review &&
    JSON.stringify([
      entry.id,
      review.draftId,
      review.draftRevision,
      review.sourceRevision,
    ]);
  const [sourcesChanged, setSourcesChanged] = useState(false);
  const reloadRequired = staleDraft || sourcesChanged;
  async function reload() {
    if (!onReloadDraft) return;
    try {
      await onReloadDraft();
      setEditedBody(undefined);
      setCheckedId(undefined);
      setEditing(false);
      setSourcesChanged(false);
    } catch {
      // The workflow reports the error and keeps the current editor intact.
    }
  }

  // 입력칸이 글 길이에 맞춰 늘어나게 높이를 기억한다.
  const [inputHeight, setInputHeight] = useState(0);
  const editable = entry.status === 'draft' && !busy && !imported;
  const body =
    entry.status === 'draft' && !imported
      ? (editedBody ?? entry.body)
      : entry.body;
  // 고친 뒤에는 밑줄 위치가 맞지 않으므로 밑줄을 그리지 않는다.
  const masked =
    entry.status !== 'draft' && !pendingClose && !archiveDraft
      ? entry.masked
      : undefined;
  const canToggle =
    masked && (masked.body !== body || masked.title !== entry.title);
  const maskedView = showMasked && canToggle ? masked : undefined;
  const visibleBody = maskedView?.body ?? body;
  const restored = !maskedView && body === entry.body ? entry.restored : [];
  const status = diaryStatusInfo[entry.status];
  const when = sameDay(entry.date, new Date()) ? '오늘' : '그날';
  const d = entry.date;
  const showActions =
    !imported &&
    (pendingClose ||
      entry.status === 'draft' ||
      (entry.status === 'stale' && !!onConfirm));
  const showArchiveActions =
    !imported &&
    !pendingClose &&
    archiveRevision !== undefined &&
    !!(onArchiveUpdate || onArchiveDelete);
  const saveLabel = entry.status === 'stale' ? '다시 확정' : '일기 확정';
  const actionLabel = pendingClose ? '대화 마치기' : saveLabel;
  const busyLabel = pendingClose ? '대화 마치는 중…' : '일기 저장 중…';

  function displayNotice() {
    if (maskedView) return '서버에 저장된 가림 상태의 일기예요.';
    if (entry.partialNativeRestore)
      return '이 기기에서 확인할 수 있는 이름만 표시했어요. 가려진 내용이 남아 있어 읽기 전용으로 볼 수 있어요.';
    if (entry.recoveredNames)
      return '백업에서 복원한 이름을 표시했어요. 이 일기는 새 기기에서 읽기 전용이에요.';
    if (canToggle) return '이 기기에서 복원한 내용이에요.';
    if (imported || syncMasked) return '서버에 저장된 가림 상태의 일기예요.';
    if (pendingClose)
      return '대화를 마치면 다음 대화에서 이 일기를 참고할 수 있어요.';
    return restoredNotice(restored);
  }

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
              {onConfirm
                ? '바뀐 대화로 다시 확정해 주세요.'
                : '대화가 저장된 기기에서 다시 확정할 수 있어요.'}
            </Text>
          </View>
        )}

        <View style={[styles.editor, editable && styles.editorActive]}>
          {archiveDraft ? (
            <TextInput
              accessibilityLabel="일기 제목"
              placeholder={diaryTitle(entry)}
              value={archiveDraft.title}
              editable={!busy}
              maxLength={120}
              onChangeText={(title) =>
                setArchiveDraft({ ...archiveDraft, title })
              }
              style={[typography.titleMedium, styles.primary, noWebOutline]}
            />
          ) : (
            <View style={styles.titleRow}>
              <Text
                style={[typography.titleMedium, styles.primary, styles.flex]}
              >
                {maskedView
                  ? diaryTitle({ ...entry, title: maskedView.title })
                  : diaryTitle(entry)}
              </Text>
              {canToggle && (
                <Pressable
                  accessibilityRole="button"
                  onPress={() => setShowMasked((current) => !current)}
                  style={styles.viewButton}
                >
                  <Text style={[typography.captionStrong, styles.viewLabel]}>
                    {maskedView ? '원문 보기' : '가림 보기'}
                  </Text>
                </Pressable>
              )}
            </View>
          )}
          <View style={styles.divider} />
          {archiveDraft ? (
            <TextInput
              multiline
              accessibilityLabel="일기 본문"
              value={archiveDraft.body}
              editable={!busy}
              onChangeText={(body) =>
                setArchiveDraft({ ...archiveDraft, body })
              }
              style={[
                typography.bodyLarge,
                styles.primary,
                styles.input,
                keepAll,
                noWebOutline,
              ]}
            />
          ) : editing && editable ? (
            <TextInput
              autoFocus
              multiline
              accessibilityLabel="일기 본문"
              value={body}
              onChangeText={setEditedBody}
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
                {splitRestored(visibleBody, restored).map((part, i) =>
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

        {onMoodSave && archiveRevision !== undefined && (
          <MoodEditor
            mood={entry.mood}
            revision={archiveRevision}
            busy={busy}
            onSave={onMoodSave}
          />
        )}
        {manageMemory && (
          <Button
            variant="secondary"
            label="이 일기의 대화 기억 관리"
            onPress={() => setMemoryOpen(true)}
          />
        )}
        {review && (
          <DiarySourceReview
            key={reviewVersion}
            sessionId={entry.id}
            review={review}
            checked={checkedId === reviewVersion}
            onCheck={() => setCheckedId(reviewVersion)}
            onStale={() => setSourcesChanged(true)}
          />
        )}
        <View style={styles.info}>
          <InfoIcon width={18} height={18} color={colors.brandOnContainer} />
          <Text style={[typography.bodyMedium, styles.infoText]}>
            {displayNotice()}
          </Text>
        </View>
      </ScrollView>

      {!imported && (showActions || showArchiveActions || error) && (
        <View style={styles.actions}>
          {error && (
            <Text accessibilityRole="alert" style={styles.error}>
              {error}
            </Text>
          )}
          {showArchiveActions &&
            (archiveDraft ? (
              <View style={styles.archiveActions}>
                <Button
                  variant="secondary"
                  label="취소"
                  disabled={busy}
                  onPress={() => setArchiveDraft(undefined)}
                />
                <Button
                  label={busy ? '저장 중…' : '수정 저장'}
                  disabled={busy || !archiveDraft.body.trim()}
                  onPress={() => {
                    void onArchiveUpdate?.(
                      { title: archiveDraft.title, body: archiveDraft.body },
                      archiveDraft.revision,
                    )
                      .then(() => setArchiveDraft(undefined))
                      .catch(() => {});
                  }}
                />
              </View>
            ) : (
              <View style={styles.archiveActions}>
                {onArchiveUpdate && (
                  <Button
                    variant="secondary"
                    label="일기 수정"
                    disabled={busy}
                    onPress={() =>
                      setArchiveDraft({
                        title: entry.title ?? '',
                        body: entry.body,
                        revision: archiveRevision,
                      })
                    }
                  />
                )}
                {onArchiveDelete && (
                  <Button
                    variant="secondary"
                    label="일기 삭제"
                    disabled={busy}
                    onPress={() => setDeleteRevision(archiveRevision)}
                  />
                )}
              </View>
            ))}
          {reloadRequired && onReloadDraft && (
            <>
              <Text accessibilityRole="alert" style={typography.bodyMedium}>
                대화나 초안이 바뀌었어요. 최신 초안을 열면 이 화면에서 수정하던
                내용은 교체돼요.
              </Text>
              <Button
                variant="secondary"
                label="최신 초안을 열고 발언 다시 검토"
                disabled={busy}
                onPress={() => void reload()}
              />
            </>
          )}
          {showActions && !onConfirm && (
            <View style={styles.pending}>
              <Badge tone="neutral" label="준비 중" />
              <Text style={[typography.caption, styles.tertiary]}>
                서버와 연결되면 확정할 수 있어요
              </Text>
            </View>
          )}
          {showActions && (
            <Button
              fullWidth
              label={busy ? busyLabel : actionLabel}
              disabled={
                !onConfirm ||
                busy ||
                !body.trim() ||
                reloadRequired ||
                (review !== undefined && checkedId !== reviewVersion)
              }
              onPress={() => {
                setEditing(false);
                onConfirm?.(body);
              }}
            />
          )}
        </View>
      )}
      {memoryOpen && (
        <MemorySheet
          sessionId={entry.id}
          onClose={() => setMemoryOpen(false)}
        />
      )}
      {deleteRevision !== undefined && (
        <BottomSheet
          visible
          onClose={() => {
            if (!busy) setDeleteRevision(undefined);
          }}
        >
          <Text
            accessibilityRole="header"
            style={[typography.titleMedium, styles.primary]}
          >
            이 일기를 삭제할까요?
          </Text>
          <Text style={[typography.bodyMedium, styles.metaText]}>
            보관함에서 이 일기를 삭제해요. 앞으로 AI는 이 일기와 일기를 만든
            대화의 모든 발언을 기억에 사용하지 않아요. 원래 대화는 대화 목록에서
            다시 읽을 수 있어요.
          </Text>
          {error && (
            <Text accessibilityRole="alert" style={styles.error}>
              {error}
            </Text>
          )}
          <View style={styles.archiveActions}>
            <Button
              variant="secondary"
              label="취소"
              disabled={busy}
              onPress={() => setDeleteRevision(undefined)}
            />
            <Button
              label={busy ? '삭제 중…' : '삭제하기'}
              disabled={busy}
              onPress={() => {
                void onArchiveDelete?.(deleteRevision).catch(() => {});
              }}
            />
          </View>
        </BottomSheet>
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
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  viewButton: {
    minHeight: 44,
    justifyContent: 'center',
    paddingHorizontal: 14,
    borderRadius: radius.r12,
    backgroundColor: colors.brandPrimaryContainer,
  },
  viewLabel: { color: colors.brandOnContainer },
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
  error: { ...typography.bodyMedium, color: colors.statusDanger },
  archiveActions: { flexDirection: 'row', gap: 8, justifyContent: 'flex-end' },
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
