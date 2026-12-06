import { useNavigation, type NavigationProp } from '@react-navigation/native';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import type { RootStackParamList } from '../navigation/RootNavigator';
import { colors, radius, typography } from '../theme/tokens';
import { modelDetails, type ModelGroup } from './modelDownloads';
import { useModelDownloads } from './ModelDownloadsContext';

export function ModelNotice({
  group,
  onLeave,
}: {
  group: ModelGroup;
  onLeave?: () => void;
}) {
  const navigation = useNavigation<NavigationProp<RootStackParamList>>();
  const { models, available, readFailed, starting } = useModelDownloads();
  const title = modelDetails[group].title;
  const inProgress =
    starting.includes(group) || models?.[group].status === 'downloading';
  const message = !available
    ? '기기 모델을 지원하는 Android 앱이 필요해요.'
    : inProgress
      ? `${title}을 준비하고 있어요. 완료되면 사용할 수 있어요.`
      : !models && !readFailed
        ? `${title}의 상태를 확인하고 있어요.`
        : readFailed
          ? '기기 모델 설정에서 모델 상태를 다시 확인해 주세요.'
          : `${title}을 다운로드해야 사용할 수 있어요.`;
  return (
    <View style={styles.notice}>
      <Text style={[typography.caption, styles.text]}>{message}</Text>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="기기 모델 설정"
        onPress={() => {
          onLeave?.();
          navigation.navigate('DeviceModels');
        }}
        style={styles.link}
      >
        <Text style={[typography.captionStrong, styles.linkText]}>
          기기 모델 설정
        </Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  notice: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingLeft: 12,
    paddingRight: 8,
    borderRadius: radius.r12,
    backgroundColor: colors.bgSubtle,
  },
  text: { flex: 1, color: colors.textSecondary, paddingVertical: 8 },
  link: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 4 },
  linkText: { color: colors.brandPrimary },
});
