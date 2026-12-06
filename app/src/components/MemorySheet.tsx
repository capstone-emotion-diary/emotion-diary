import {
  useReviewSensitiveEdits,
  type SensitiveEditAttempt,
} from '../settings/reviewSensitiveEdits';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Platform, Text, TextInput, View } from 'react-native';
import type { BackgroundConversation } from '../../modules/local-identity/conversation';
import { assertMaskedContacts } from '../../modules/local-identity/pipeline';
import { useAuth } from '../auth/AuthContext';
import { localId } from '../conversation/local';
import { colors, typography } from '../theme/tokens';
import { BottomSheet } from './BottomSheet';
import { useRequiredModel } from '../settings/ModelDownloadsContext';
import { ModelNotice } from '../settings/ModelNotice';
import { Button } from './Button';

type Row = {
  id: string;
  text: string;
  revision: number;
  origin?: string;
  kind?: string;
  editable: boolean;
  date?: string;
};
type Result = { rows: Row[]; closed: boolean; excluded: boolean };
function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw Error('invalid_memory_response');
  return value as Record<string, unknown>;
}
async function decode(
  value: unknown,
  sid: string,
  references: boolean,
  device?: BackgroundConversation,
): Promise<Result> {
  const response = record(value);
  const items = references ? response.sources : response.turns;
  if (response.session_id !== sid || !Array.isArray(items))
    throw Error('invalid_memory_response');
  const rows = await Promise.all(
    items.map(async (raw) => {
      const r = record(raw);
      const id = references ? r.source_id : r.request_id;
      if (typeof id !== 'string' || typeof r.masked_text !== 'string')
        throw Error('invalid_memory_response');
      const origin =
        references && typeof r.session_id === 'string' ? r.session_id : sid;
      assertMaskedContacts(r.masked_text);
      let text = r.masked_text;
      let editable = false;
      if (device) {
        try {
          text = await device.restoreMemoryText(origin, text);
          editable = true;
        } catch {
          /* Another device can read the masked record. */
        }
      }
      return {
        id,
        text,
        origin,
        editable,
        revision: typeof r.revision === 'number' ? r.revision : 0,
        kind: typeof r.source_kind === 'string' ? r.source_kind : undefined,
        date: typeof r.recorded_at === 'string' ? r.recorded_at : undefined,
      };
    }),
  );
  return {
    rows,
    closed: response.closed === true,
    excluded: response.excluded === true,
  };
}

export function MemorySheet({
  sessionId,
  turnId,
  onClose,
}: {
  sessionId: string;
  turnId?: string;
  onClose: () => void;
}) {
  const reviewSensitiveEdits = useReviewSensitiveEdits();
  const { session, openConversation, requestAI } = useAuth();
  const required = useRequiredModel('identity');
  const [target, setTarget] = useState({ sid: sessionId, rid: turnId });
  const [result, setResult] = useState<Result>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  const [edit, setEdit] = useState<{ row: Row; text: string }>();
  const [removal, setRemoval] = useState<Row | 'session'>();
  const device = useRef<BackgroundConversation | undefined>(undefined);
  const active = useRef(true);
  const attempt = useRef<
    (SensitiveEditAttempt & { key: string; id: string }) | undefined
  >(undefined);
  const loading = useRef(false);
  const { sid, rid } = target;
  const references = !!rid;
  const fetchRecords = useCallback(async () => {
    const native =
      Platform.OS === 'android'
        ? await openConversation().catch(() => undefined)
        : undefined;
    const path = '/v1/conversations/' + encodeURIComponent(sid) + '/memory';
    const response =
      session?.kind === 'account'
        ? await requestAI(
            'GET',
            rid ? path + '?request_id=' + encodeURIComponent(rid) : path,
          )
        : await native?.readMemoryDetails(sid, rid);
    const snapshot = await decode(response, sid, !!rid, native);
    return { native, snapshot };
  }, [openConversation, requestAI, rid, session, sid]);
  useEffect(() => {
    active.current = true;
    let current = true;
    void fetchRecords()
      .then(({ native, snapshot }) => {
        if (current) {
          device.current = native;
          setResult(snapshot);
        }
      })
      .catch(() => {
        if (current) setError('기억 내용을 불러오지 못했어요.');
      });
    return () => {
      current = false;
      active.current = false;
    };
  }, [fetchRecords, reload]);
  function clearView() {
    setResult(undefined);
    setEdit(undefined);
    setRemoval(undefined);
    setError('');
  }
  function reloadView() {
    clearView();
    setReload((n) => n + 1);
  }
  async function change() {
    if (loading.current || (!removal && !edit)) return;
    if (edit && !removal && required) return;
    loading.current = true;
    setBusy(true);
    setError('');
    try {
      const path = '/v1/conversations/' + encodeURIComponent(sid) + '/memory';
      if (removal === 'session') {
        if (session?.kind === 'account') await requestAI('DELETE', path);
        else if (device.current) await device.current.excludeMemory(sid);
        else throw Error('no_device');
      } else {
        const row = removal || edit!.row;
        const key = JSON.stringify([
          sid,
          row.id,
          row.revision,
          removal ? 'delete' : 'correct',
          edit?.text,
        ]);
        if (attempt.current?.key !== key)
          attempt.current = { key, id: localId('memory-change') };
        const id = attempt.current.id;
        if (removal) {
          if (session?.kind === 'account')
            await requestAI('POST', path + '/amendments', {
              source_request_id: row.id,
              request_id: id,
              expected_memory_revision: row.revision,
              delete: true,
            });
          else if (device.current)
            await device.current.amendMemory(
              sid,
              row.id,
              id,
              row.revision,
              true,
            );
          else throw Error('no_device');
        } else {
          if (!device.current) throw Error('no_device');
          const [protectedText] = await reviewSensitiveEdits(attempt.current, [
            edit!.text,
          ]);
          await device.current.correctMemory(
            sid,
            row.id,
            id,
            row.revision,
            protectedText,
            attempt.current.beforeDispatch,
          );
        }
      }
      if (active.current) {
        attempt.current = undefined;
        reloadView();
      }
    } catch (cause) {
      if (edit && !removal && !attempt.current?.dispatched)
        attempt.current = undefined;
      if (
        active.current &&
        !(
          cause instanceof Error && cause.message === 'sensitive_edit_cancelled'
        )
      )
        setError(
          '기억을 변경하지 못했어요. 목록을 다시 불러오거나 수정할 문장을 확인해 주세요.',
        );
    } finally {
      loading.current = false;
      if (active.current) setBusy(false);
    }
  }
  return (
    <BottomSheet
      visible
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <Text style={typography.titleMedium}>
        {references ? 'AI에 제공된 참고 후보' : '대화 기억 관리'}
      </Text>
      {error && (
        <>
          <Text accessibilityRole="alert">{error}</Text>
          <Button
            variant="secondary"
            label="다시 불러오기"
            disabled={busy}
            onPress={reloadView}
          />
        </>
      )}
      {!result && !error && <Text>기록을 불러오는 중이에요.</Text>}
      {result && (
        <>
          {!references && (
            <Text>
              {result.excluded
                ? '다음 대화의 기억에서 제외된 대화예요.'
                : '발언을 정정하면 새 내용이 다음 대화의 기억에 반영돼요.'}
            </Text>
          )}
          {required &&
            !references &&
            result.closed &&
            !result.excluded &&
            !removal &&
            result.rows.some((row) => row.editable) && (
              <ModelNotice group={required} onLeave={onClose} />
            )}
          {!result.rows.length && (
            <Text>
              {references
                ? '현재 확인할 수 있는 참고 기록이 없어요.'
                : '기억에 남은 발언이 없어요.'}
            </Text>
          )}
          {result.rows.map((row) => (
            <View key={row.id} style={{ gap: 6 }}>
              {references && (
                <Text style={typography.caption}>
                  {row.kind === 'confirmed_diary' ? '확정 일기' : '지난 대화'}{' '}
                  {row.date ? new Date(row.date).toLocaleDateString() : ''}
                </Text>
              )}
              <Text selectable style={typography.bodyMedium}>
                {row.text}
              </Text>
              {references && row.origin && (
                <Button
                  label="이 대화의 기억 관리"
                  variant="ghost"
                  disabled={busy}
                  onPress={() => {
                    clearView();
                    setTarget({ sid: row.origin ?? sid, rid: undefined });
                  }}
                />
              )}
              {!references &&
                result.closed &&
                !result.excluded &&
                !edit &&
                !removal && (
                  <>
                    {row.editable && (
                      <Button
                        label="발언 정정"
                        variant="secondary"
                        disabled={!!required}
                        onPress={() => setEdit({ row, text: row.text })}
                      />
                    )}
                    <Button
                      label="이 발언만 기억에서 제외"
                      variant="ghost"
                      onPress={() => setRemoval(row)}
                    />
                  </>
                )}
            </View>
          ))}
          {edit && (
            <>
              <TextInput
                multiline
                accessibilityLabel="정정할 발언"
                style={{
                  padding: 12,
                  color: colors.textPrimary,
                  borderWidth: 1,
                }}
                value={edit.text}
                onChangeText={(text) => setEdit({ ...edit, text })}
                editable={!busy}
              />
              <Button
                label="정정 저장"
                disabled={busy || !edit.text.trim() || !!required}
                onPress={() => void change()}
              />
            </>
          )}
          {!references &&
            result.closed &&
            !result.excluded &&
            !edit &&
            !removal && (
              <Button
                variant="secondary"
                label="대화 전체를 기억에서 제외"
                onPress={() => setRemoval('session')}
              />
            )}
          {removal && (
            <>
              <Text>
                {removal === 'session'
                  ? '이 대화의 모든 발언을 다음 대화의 기억에서 제외할까요?'
                  : '선택한 발언을 다음 대화의 기억에서 제외할까요?'}
              </Text>
              <Button
                label="제외 확정"
                disabled={busy}
                onPress={() => void change()}
              />
            </>
          )}
          {(edit || removal) && (
            <Button
              label="취소"
              variant="ghost"
              disabled={busy}
              onPress={() => {
                setEdit(undefined);
                setRemoval(undefined);
              }}
            />
          )}
        </>
      )}
      <Button
        label="닫기"
        variant="secondary"
        disabled={busy}
        onPress={onClose}
      />
    </BottomSheet>
  );
}
