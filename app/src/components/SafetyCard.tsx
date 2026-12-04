import { useState } from 'react';
import { Linking, Pressable, StyleSheet, Text, View } from 'react-native';

import InfoIcon from '../assets/icons/info.svg';
import { keepAll } from '../theme/text';
import { colors, radius, typography } from '../theme/tokens';
import { Button } from './Button';

type SafetyCardProps = {
  onClose: () => void;
};

const CONTACTS = [
  {
    name: '자살예방 상담전화 109',
    detail: '24시간 · 국번 없이 109',
    action: '전화',
    url: 'tel:109',
  },
  {
    name: '상담 이용 안내',
    detail: '109 공식 안내',
    action: '열기',
    url: 'https://www.129.go.kr/109',
  },
];

// 11 위험 내용 안내 (F7) 카드. 대화를 막지 않고 메시지 사이에 보이며 닫을 수 있다.
export function SafetyCard({ onClose }: SafetyCardProps) {
  const [error, setError] = useState('');
  return (
    <View accessibilityRole="summary" style={styles.card}>
      <View style={styles.header}>
        <InfoIcon width={20} height={20} color={colors.textPrimary} />
        <Text style={[typography.titleSmall, styles.primary]}>
          혼자 견디지 않아도 돼요
        </Text>
      </View>
      {CONTACTS.map((c) => (
        <View key={c.name} style={styles.contact}>
          <View style={styles.contactText}>
            <Text style={[typography.bodyStrong, styles.primary]}>
              {c.name}
            </Text>
            <Text style={[typography.caption, styles.tertiary]}>
              {c.detail}
            </Text>
          </View>
          <Button
            onPress={() => {
              setError('');
              void Linking.openURL(c.url).catch(() =>
                setError(
                  '열 수 없어요. 전화 앱이나 웹 브라우저에서 직접 이용해 주세요.',
                ),
              );
            }}
            variant="tonal"
            label={c.action}
            style={styles.contactButton}
          />
        </View>
      ))}
      {!!error && (
        <Text accessibilityRole="alert" style={typography.caption}>
          {error}
        </Text>
      )}
      <Text style={[typography.caption, styles.secondary, keepAll]}>
        위급하면 119·112에 바로 연락하세요. 이 안내는 폰 안에서 판단했고, 서버로
        따로 보내지 않아요.
      </Text>
      <Pressable
        accessibilityRole="button"
        hitSlop={8}
        onPress={onClose}
        style={styles.close}
      >
        <Text style={[typography.labelMedium, styles.tertiary]}>닫기</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    gap: 12,
    padding: 16,
    borderRadius: radius.r16,
    borderWidth: 1.5,
    borderColor: colors.brandPrimaryContainer,
    backgroundColor: colors.bgSurface,
  },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  contact: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: radius.r12,
    backgroundColor: colors.bgSubtle,
  },
  contactText: {
    flex: 1,
    gap: 2,
  },
  contactButton: {
    width: 72,
  },
  pending: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  close: {
    alignSelf: 'flex-start',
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
});
