import { useCallback, useRef, useState } from 'react';
import { useFocusEffect } from '@react-navigation/native';
import { Platform } from 'react-native';

import { conversationNative } from '../../modules/local-identity';
import { nativeStorage } from '../../modules/local-identity/background';
import {
  readDirectory,
  reviewDirectoryEntry,
  type DirectoryDecision,
} from '../../modules/local-identity/people';
import { PeopleScreen } from '../screens/PeopleScreen';
import { useAuth } from '../auth/AuthContext';
import { samplePeople } from '../dev/samples';

export function DevicePeople({ onSettings }: { onSettings: () => void }) {
  const { session } = useAuth();
  const [sample, setSample] = useState(false);
  const [data, setData] = useState<Awaited<ReturnType<typeof readDirectory>>>({
    version: 0,
    entries: [],
    links: [],
  });
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const active = useRef(0);
  const account = session?.kind === 'account' ? session : undefined;
  const refresh = useCallback(
    async (generation: number) => {
      if (!account || Platform.OS !== 'android') return;
      const value = await readDirectory(
        nativeStorage(conversationNative()),
        account.user.id,
        account.server,
      );
      if (active.current === generation) setData(value);
    },
    [account],
  );
  useFocusEffect(
    useCallback(() => {
      const generation = ++active.current;
      setBusy(false);
      setNotice('');
      setData({ version: 0, entries: [], links: [] });
      void refresh(generation).catch(() => {
        if (active.current === generation)
          setNotice('이 기기의 인물 목록을 불러올 수 없어요.');
      });
      return () => {
        active.current++;
      };
    }, [refresh]),
  );
  async function review(id: string, decision: DirectoryDecision) {
    if (!account || busy) return;
    const generation = active.current;
    setBusy(true);
    try {
      const native = conversationNative();
      await reviewDirectoryEntry(
        nativeStorage(native),
        account.user.id,
        account.server,
        id,
        data.version,
        decision,
        () => native.uuid(),
      );
      if (active.current === generation)
        setNotice('인물 확인 결과를 이 기기에 저장했어요.');
    } catch {
      if (active.current === generation)
        setNotice(
          '목록이 변경됐거나 저장하지 못했어요. 최신 목록에서 다시 선택해 주세요.',
        );
    } finally {
      try {
        await refresh(generation);
      } catch {
        if (active.current === generation)
          setNotice('인물 목록을 다시 불러올 수 없어요.');
      }
      if (active.current === generation) setBusy(false);
    }
  }
  return (
    <PeopleScreen
      entities={sample && !account ? samplePeople : data.entries}
      onSettings={onSettings}
      links={data.links}
      notice={
        notice ||
        (account && Platform.OS !== 'android'
          ? '실제 대응표는 일기를 작성한 Android 기기에서 확인할 수 있어요.'
          : undefined)
      }
      onReview={
        account && Platform.OS === 'android' && !sample ? review : undefined
      }
      busy={busy}
      devSample={
        __DEV__ && !account
          ? { showing: sample, toggle: () => setSample((v) => !v) }
          : undefined
      }
    />
  );
}
