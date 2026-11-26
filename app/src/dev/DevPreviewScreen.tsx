import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import ChevronIcon from '../assets/icons/chevron-right.svg';
import { TopBar } from '../components/TopBar';
import { colors, radius, typography } from '../theme/tokens';

export type DevScene =
  'sendCheck' | 'whoCheck' | 'maskPicker' | 'sentContent' | 'errors' | 'safety';

const SCENES: { scene: DevScene; title: string; description: string }[] = [
  {
    scene: 'sendCheck',
    title: '02-1 보내기 전 확인',
    description: '가린 문장 · 누구인지 확인 · 가릴 항목',
  },
  {
    scene: 'whoCheck',
    title: '02 인물 확인',
    description: '같은 이름 후보만 따로 묻는 시트',
  },
  {
    scene: 'maskPicker',
    title: '02-2 직접 가리기',
    description: '02-1 위에 종류 선택이 열린 상태',
  },
  {
    scene: 'sentContent',
    title: '03 보낸 내용 보기',
    description: '가린 부분을 눌러 서버 값·원문 보기',
  },
  {
    scene: 'errors',
    title: '09 오류·재전송',
    description: '연락처 남음 · 다시 보내는 중 · 답변 숨김',
  },
  {
    scene: 'safety',
    title: '11 위험 내용 안내',
    description: '상담 창구 카드(감지 로직 없음)',
  },
];

type DevPreviewScreenProps = {
  onBack: () => void;
  onOpen: (scene: DevScene) => void;
};

// 개발 빌드 전용: 서버·마스킹 연결 전이라 실제 흐름에서 볼 수 없는 화면을 Figma 가상 예시로 띄운다.
export function DevPreviewScreen({ onBack, onOpen }: DevPreviewScreenProps) {
  return (
    <SafeAreaView style={styles.screen} edges={['top', 'bottom']}>
      <TopBar title="개발용 화면 미리보기" onBack={onBack} />
      <ScrollView contentContainerStyle={styles.content}>
        <Text style={[typography.caption, styles.note]}>
          개발 빌드에서만 보여요. 예시는 Figma의 가상 문장이고, 버튼을 눌러도
          서버로 아무것도 보내지 않아요.
        </Text>
        <View style={styles.card}>
          {SCENES.map((s, i) => (
            <Pressable
              key={s.scene}
              accessibilityRole="button"
              onPress={() => onOpen(s.scene)}
              style={[styles.row, i > 0 && styles.divider]}
            >
              <View style={styles.rowText}>
                <Text style={[typography.bodyStrong, styles.primary]}>
                  {s.title}
                </Text>
                <Text style={[typography.caption, styles.secondary]}>
                  {s.description}
                </Text>
              </View>
              <ChevronIcon width={20} height={20} color={colors.textTertiary} />
            </Pressable>
          ))}
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: colors.bgCanvas,
  },
  content: {
    gap: 12,
    paddingHorizontal: 16,
    paddingVertical: 12,
  },
  note: {
    color: colors.textTertiary,
  },
  card: {
    borderRadius: radius.r16,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
    overflow: 'hidden',
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingHorizontal: 16,
    paddingVertical: 12,
  },
  divider: {
    borderTopWidth: 1,
    borderTopColor: colors.borderDefault,
  },
  rowText: {
    flex: 1,
    gap: 2,
  },
  primary: {
    color: colors.textPrimary,
  },
  secondary: {
    color: colors.textSecondary,
  },
});
