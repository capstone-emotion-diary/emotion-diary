import { useState } from 'react';
import { Text, View } from 'react-native';
import { useAuth } from '../auth/AuthContext';
import type { DiaryEntry } from './types';
import { Button } from '../components/Button';
import { typography } from '../theme/tokens';

export function DiarySourceReview({
  sessionId,
  review,
  checked,
  onCheck,
  onStale,
}: {
  sessionId: string;
  review: NonNullable<DiaryEntry['sourceReview']>;
  checked: boolean;
  onCheck: () => void;
  onStale: () => void;
}) {
  const { openConversation } = useAuth();
  const [sources, setSources] = useState<string[]>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  async function load() {
    setLoading(true);
    setError(false);
    try {
      const client = await openConversation();
      setSources(
        await client.diarySources(sessionId, review.draftId, review.requestIds),
      );
    } catch (cause) {
      if (
        cause instanceof Error &&
        ['stale_diary_revision', 'diary_draft_not_found'].includes(
          cause.message,
        )
      )
        onStale();
      else setError(true);
    } finally {
      setLoading(false);
    }
  }
  return (
    <View style={{ gap: 8 }}>
      <Text selectable style={typography.caption}>
        원본 대화 {sessionId} · 대화 버전 {review.sourceRevision} · 초안 버전{' '}
        {review.draftRevision}
      </Text>
      {sources ? (
        <>
          <Text style={typography.titleSmall}>일기에 쓰인 내 발언</Text>
          {sources.map((text, i) => (
            <Text
              key={review.requestIds[i]}
              selectable
              style={typography.bodyMedium}
            >
              {text}
            </Text>
          ))}
          <Button
            label={checked ? '발언 확인 완료' : '이 발언들을 확인했어요'}
            disabled={checked}
            onPress={onCheck}
          />
        </>
      ) : (
        <Button
          variant="secondary"
          disabled={loading}
          label={loading ? '발언 불러오는 중…' : '일기에 쓰인 발언 확인'}
          onPress={() => void load()}
        />
      )}
      {error && (
        <Text accessibilityRole="alert">
          발언을 불러오지 못했어요. 다시 확인해 주세요.
        </Text>
      )}
    </View>
  );
}
