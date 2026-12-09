import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { TopBar } from '../components/TopBar';
import { useModelDownloads } from '../settings/ModelDownloadsContext';
import {
  modelDetails,
  modelError,
  modelGroups,
  type ModelGroup,
} from '../settings/modelDownloads';
import { colors, radius, typography } from '../theme/tokens';

export function DeviceModelsScreen({ onBack }: { onBack: () => void }) {
  const { available, models, readFailed, hasSource, refresh } =
    useModelDownloads();
  return (
    <SafeAreaView style={styles.screen} edges={['top', 'bottom']}>
      <TopBar title="기기 모델" onBack={onBack} />
      <ScrollView contentContainerStyle={styles.content}>
        <Text style={[typography.bodyMedium, styles.secondary]}>
          사용할 기능의 모델을 선택하세요. 다운로드한 모델은 이 기기에 보관해요.
        </Text>
        {!available ? (
          <Text accessibilityRole="alert" style={typography.bodyMedium}>
            기기 모델을 지원하는 Android 앱이 필요해요.
          </Text>
        ) : readFailed ? (
          <View style={styles.card}>
            <Text accessibilityRole="alert" style={typography.bodyMedium}>
              기기의 모델 상태를 읽지 못했어요.
            </Text>
            <Button
              label="모델 상태 다시 확인"
              variant="secondary"
              onPress={() => void refresh()}
            />
          </View>
        ) : !hasSource &&
          models &&
          modelGroups.some((group) => models[group].status !== 'ready') ? (
          <Text accessibilityRole="alert" style={typography.bodyMedium}>
            모델을 받으려면 앱의 서비스 서버 연결 설정을 확인해 주세요.
          </Text>
        ) : null}
        {modelGroups.map((group) => (
          <ModelCard group={group} key={group} />
        ))}
      </ScrollView>
    </SafeAreaView>
  );
}

function ModelCard({ group }: { group: ModelGroup }) {
  const { models, starting, failures, available, hasSource, download } =
    useModelDownloads();
  const detail = modelDetails[group];
  const model = models?.[group];
  const running = starting.includes(group) || model?.status === 'downloading';
  const ready = model?.status === 'ready';
  const failure =
    !running &&
    !ready &&
    (model?.error ||
      failures[group] ||
      (model?.status === 'error' ? 'network' : undefined));
  const status = ready
    ? '준비 완료'
    : running
      ? '다운로드 중'
      : failure
        ? '다운로드 실패'
        : model
          ? '다운로드 필요'
          : '상태 확인 전';
  const percent =
    model && model.totalBytes > 0
      ? Math.min(
          100,
          Math.max(
            0,
            Math.floor((100 * model.completedBytes) / model.totalBytes),
          ),
        )
      : 0;
  return (
    <View style={styles.card}>
      <View style={styles.cardHeader}>
        <Text
          accessibilityRole="header"
          style={[typography.titleSmall, styles.title]}
        >
          {detail.title}
        </Text>
        <Badge
          label={status}
          tone={ready ? 'brand' : failure ? 'warning' : 'neutral'}
        />
      </View>
      <Text style={[typography.bodyMedium, styles.secondary]}>
        {detail.description}
      </Text>
      <Text style={[typography.caption, styles.secondary]}>
        다운로드 {detail.transfer} · 기기 저장 공간 {detail.storage}
      </Text>
      {running && (
        <View style={styles.progressGroup}>
          <View
            accessibilityRole="progressbar"
            accessibilityLabel={detail.title + ' 다운로드 진행률'}
            accessibilityValue={{ min: 0, max: 100, now: percent }}
            style={styles.track}
          >
            <View style={[styles.fill, { width: `${percent}%` }]} />
          </View>
          <Text style={[typography.captionStrong, styles.secondary]}>
            {percent}%
          </Text>
        </View>
      )}
      {failure && (
        <Text
          accessibilityRole="alert"
          style={[typography.caption, styles.secondary]}
        >
          {modelError(failure)}
        </Text>
      )}
      {!ready && !running && (
        <Button
          label={detail.title + (failure ? ' 다시 시도' : ' 다운로드')}
          variant="tonal"
          disabled={!available || !hasSource || !model}
          onPress={() => void download(group)}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bgCanvas },
  content: { gap: 12, padding: 16, paddingBottom: 28 },
  card: {
    gap: 10,
    borderRadius: radius.r16,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
    padding: 16,
  },
  cardHeader: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  title: { flex: 1, color: colors.textPrimary },
  secondary: { color: colors.textSecondary },
  progressGroup: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  track: {
    flex: 1,
    height: 6,
    borderRadius: radius.full,
    overflow: 'hidden',
    backgroundColor: colors.brandPrimaryContainer,
  },
  fill: { height: 6, backgroundColor: colors.brandPrimary },
});
