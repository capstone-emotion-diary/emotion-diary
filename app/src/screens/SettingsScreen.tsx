import { useSafetyPreferences } from '../settings/SafetyPreferences';
import { useState, type FC } from 'react';
import {
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import type { SvgProps } from 'react-native-svg';

import AlertIcon from '../assets/icons/alert.svg';
import ChevronIcon from '../assets/icons/chevron-right.svg';
import EyeIcon from '../assets/icons/eye.svg';
import InfoIcon from '../assets/icons/info.svg';
import LockIcon from '../assets/icons/lock.svg';
import ShieldIcon from '../assets/icons/shield.svg';
import TrashIcon from '../assets/icons/trash.svg';
import UsersIcon from '../assets/icons/users.svg';
import { BottomSheet } from '../components/BottomSheet';
import {
  DeviceDataSheet,
  type DeviceDataPage,
} from '../settings/DeviceDataSheet';
import { useAuth } from '../auth/AuthContext';
import { ChoicePill } from '../components/ChoicePill';
import {
  REVIEW_MODE_LABELS,
  useSettings,
  type ReviewMode,
} from '../settings/SettingsContext';
import { Badge } from '../components/Badge';
import { TopBar } from '../components/TopBar';
import { colors, radius, typography } from '../theme/tokens';

type Row = {
  title: string;
  description: string;
  Icon: FC<SvgProps>;
  // 없으면 아직 화면이 없는 항목이라 누를 수 없고 "준비 중"으로 보인다.
  onPress?: () => void;
};

type SettingsScreenProps = {
  onBack: () => void;
  onSensitive: () => void;
  onAccount: () => void;
  onModels: () => void;
  // 개발 빌드에서만 넘긴다. "개발용" 구역에 화면 미리보기 줄이 생긴다.
  onDevPreview?: () => void;
};

// 08 설정
export function SettingsScreen({
  onBack,
  onSensitive,
  onAccount,
  onModels,
  onDevPreview,
}: SettingsScreenProps) {
  const safety = useSafetyPreferences();
  const { reviewMode, setReviewMode } = useSettings();
  const { session } = useAuth();
  const [devicePage, setDevicePage] = useState<DeviceDataPage>();
  const mobileAccount =
    Platform.OS === 'android' && session?.kind === 'account';
  const [choosingMode, setChoosingMode] = useState(false);
  const [peopleGuideOpen, setPeopleGuideOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(false);
  async function selectMode(mode: ReviewMode) {
    if (saving) return;
    setSaving(true);
    setSaveError(false);
    try {
      await setReviewMode(mode);
      setChoosingMode(false);
    } catch {
      setSaveError(true);
    } finally {
      setSaving(false);
    }
  }
  const sections: { title: string; rows: Row[] }[] = [
    ...(Platform.OS === 'android'
      ? [
          {
            title: '기기',
            rows: [
              {
                title: '기기 모델',
                description: '인물 판정 · 문장 일반화 모델 다운로드',
                Icon: ShieldIcon,
                onPress: onModels,
              },
            ],
          },
        ]
      : []),
    {
      title: '개인정보 보호',
      rows: [
        {
          title: '인물 확인 방식',
          description: '문맥 연결 · 모델이 판단하고 애매하면 물어봐요',
          Icon: UsersIcon,
          onPress: () => setPeopleGuideOpen(true),
        },
        {
          title: '위험 내용 안내',
          description: safety.enabled
            ? '켜짐 · 기기에서 도움을 요청하는 표현을 확인해요'
            : '꺼짐',
          onPress: safety.toggle
            ? () => {
                setSaveError(false);
                void safety.toggle?.().catch(() => setSaveError(true));
              }
            : undefined,
          Icon: ShieldIcon,
        },
        {
          title: '보내기 전 확인 방식',
          description: reviewMode
            ? REVIEW_MODE_LABELS[reviewMode]
            : '설정을 불러오는 중',
          Icon: EyeIcon,
          onPress: reviewMode
            ? () => {
                setSaveError(false);
                setChoosingMode(true);
              }
            : undefined,
        },
        {
          title: '민감정보 처리',
          description: '건강·종교·정치 성향 등 범주별 전송 방식',
          Icon: AlertIcon,
          onPress: onSensitive,
        },
      ],
    },
    {
      title: '계정',
      rows: [
        {
          title: '로그인·계정',
          description: '로그인한 이메일 · 로그아웃',
          Icon: LockIcon,
          onPress: onAccount,
        },
      ],
    },
    {
      title: '정보',
      rows: [
        {
          title: '내 이야기는 어디까지 나가나요?',
          description: '가린 문장만 서버와 AI로 가요',
          Icon: InfoIcon,
          onPress: () => setDevicePage('flow'),
        },
        {
          title: '기기 변경과 대응표 복구',
          description: mobileAccount
            ? '암호화 백업 만들기 · 가져오기'
            : '새 기기에서 볼 수 있는 기록',
          Icon: LockIcon,
          onPress: () => setDevicePage('recovery'),
        },
        {
          title: '이 폰의 대응표 지우기',
          description: '지우면 지난 기억을 이름으로 볼 수 없어요',
          Icon: TrashIcon,
          onPress: () => setDevicePage(mobileAccount ? 'erase' : 'recovery'),
        },
      ],
    },
    ...(onDevPreview
      ? [
          {
            title: '개발용',
            rows: [
              {
                title: '개발용 화면 미리보기',
                description: '보내기 전 확인·보낸 내용·오류·위험 안내',
                Icon: EyeIcon,
                onPress: onDevPreview,
              },
            ],
          },
        ]
      : []),
  ];

  return (
    <SafeAreaView style={styles.screen} edges={['top', 'bottom']}>
      <TopBar title="설정" onBack={onBack} />
      <ScrollView contentContainerStyle={styles.content}>
        {sections.map((section) => (
          <View key={section.title} style={styles.section}>
            <Text
              accessibilityRole="header"
              style={[typography.captionStrong, styles.sectionTitle]}
            >
              {section.title}
            </Text>
            <View style={styles.card}>
              {section.rows.map((row, index) => (
                <SettingsRow key={row.title} row={row} first={index === 0} />
              ))}
            </View>
          </View>
        ))}
        {saveError && !choosingMode && (
          <Text accessibilityRole="alert">
            설정을 저장하지 못했어요. 다시 눌러 주세요.
          </Text>
        )}
      </ScrollView>
      <BottomSheet
        visible={peopleGuideOpen}
        onClose={() => setPeopleGuideOpen(false)}
      >
        <Text
          accessibilityRole="header"
          style={[typography.titleMedium, styles.title]}
        >
          인물 확인 방식
        </Text>
        <Text style={[typography.bodyMedium, styles.description]}>
          Android 기기에서 이름과 별칭을 찾고, 보관된 대상과 문맥을 비교해요.
          같은 이름이 여럿이거나 연결이 분명하지 않으면 보내기 전에 누구를
          가리키는지 물어요.
        </Text>
        <Text style={[typography.bodyMedium, styles.description]}>
          확인 창에서 기존 사람을 고르거나 ‘새로운 사람이에요’를 선택하세요. 새
          사람은 별도의 가림 표시를 받아요.
        </Text>
        <Text style={[typography.bodyMedium, styles.description]}>
          인물 탭에서 자동으로 연결된 대상을 확인하고, 다른 사람을 가리킨 언급은
          따로 나눌 수 있어요. 나눈 뒤에 작성하는 대화부터 새 가림 표시를
          사용해요.
        </Text>
      </BottomSheet>
      {devicePage && (
        <DeviceDataSheet
          page={devicePage}
          onClose={() => setDevicePage(undefined)}
        />
      )}
      <BottomSheet
        visible={choosingMode}
        onClose={() => setChoosingMode(false)}
      >
        <View style={styles.titleRow}>
          <EyeIcon width={20} height={20} color={colors.textPrimary} />
          <Text
            accessibilityRole="header"
            style={[typography.titleMedium, styles.title]}
          >
            보내기 전 확인 방식
          </Text>
        </View>
        <Text style={[typography.bodyMedium, styles.description]}>
          애매할 때만 확인하면 누구를 가리키는지 확인이 필요한 표현에서 멈춰요.
          전화번호와 이메일은 두 방식 모두 가려요.
        </Text>
        <View
          accessibilityRole="radiogroup"
          accessibilityLabel="보내기 전 확인 방식"
          style={styles.modeOptions}
        >
          {(['always', 'ambiguous'] as const).map((mode) => (
            <ChoicePill
              key={mode}
              label={REVIEW_MODE_LABELS[mode]}
              selected={reviewMode === mode}
              disabled={saving}
              onPress={() => void selectMode(mode)}
            />
          ))}
        </View>
        {saveError && (
          <Text accessibilityRole="alert" style={typography.bodyMedium}>
            설정을 저장하지 못했어요. 다시 선택해 주세요.
          </Text>
        )}
      </BottomSheet>
    </SafeAreaView>
  );
}

function SettingsRow({ row, first }: { row: Row; first: boolean }) {
  const enabled = Boolean(row.onPress);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled: !enabled }}
      disabled={!enabled}
      onPress={row.onPress}
      style={({ pressed }) => [
        styles.row,
        !first && styles.divider,
        pressed && styles.pressed,
      ]}
    >
      <row.Icon
        width={22}
        height={22}
        color={enabled ? colors.textSecondary : colors.textTertiary}
      />
      <View style={styles.rowText}>
        <View style={styles.titleRow}>
          <Text
            style={[
              typography.titleSmall,
              { color: enabled ? colors.textPrimary : colors.textSecondary },
            ]}
          >
            {row.title}
          </Text>
          {!enabled && <Badge tone="neutral" label="준비 중" />}
        </View>
        <Text style={[typography.caption, styles.description]}>
          {row.description}
        </Text>
      </View>
      {/* 설명 줄 너비를 Figma와 맞추려고 화살표 자리는 항상 둔다. */}
      <View style={styles.chevron}>
        {enabled && (
          <ChevronIcon width={20} height={20} color={colors.textTertiary} />
        )}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: colors.bgCanvas,
  },
  content: {
    gap: 20,
    paddingHorizontal: 16,
    paddingTop: 12,
    paddingBottom: 24,
  },
  title: { color: colors.textPrimary },
  modeOptions: { flexDirection: 'row', gap: 8, flexWrap: 'wrap' },
  section: {
    gap: 8,
  },
  sectionTitle: {
    color: colors.textSecondary,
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
    gap: 10,
    minHeight: 60,
    paddingVertical: 10,
    paddingHorizontal: 16,
  },
  divider: {
    borderTopWidth: 1,
    borderTopColor: colors.borderDefault,
  },
  pressed: {
    backgroundColor: colors.bgSubtle,
  },
  rowText: {
    flex: 1,
    gap: 2,
  },
  description: {
    color: colors.textSecondary,
  },
  titleRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    columnGap: 6,
    rowGap: 4,
  },
  chevron: {
    width: 20,
  },
});
