import { useState, type ReactNode } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import BookIcon18 from '../assets/icons/book-18.svg';
import BookIcon28 from '../assets/icons/book-28.svg';
import ChatIcon18 from '../assets/icons/chat-18.svg';
import ChatIcon28 from '../assets/icons/chat-28.svg';
import LockIcon from '../assets/icons/lock-14-secondary.svg';
import PencilIcon from '../assets/icons/pencil-14.svg';
import ShieldIcon from '../assets/icons/shield-28.svg';
import UsersIcon14 from '../assets/icons/users-14.svg';
import UsersIcon18 from '../assets/icons/users-18.svg';
import { Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { ChatBubble } from '../components/ChatBubble';
import { IconCircle } from '../components/IconCircle';
import { MaskCover } from '../components/MaskCover';
import { PageDots } from '../components/PageDots';
import { colors, radius, typography } from '../theme/tokens';

type OnboardingScreenProps = {
  // 건너뛰기 또는 마지막 페이지의 시작하기 → 00 로그인
  onFinish: () => void;
};

const TOTAL_STEPS = 3;

// 00 온보딩 1/3 ~ 3/3: 앱 소개 세 장.
export function OnboardingScreen({ onFinish }: OnboardingScreenProps) {
  const [step, setStep] = useState(1);
  const isLast = step === TOTAL_STEPS;

  return (
    <SafeAreaView style={styles.screen} edges={['top', 'bottom']}>
      <View style={styles.top}>
        {!isLast && (
          <Button label="건너뛰기" variant="ghost" onPress={onFinish} />
        )}
      </View>

      <ScrollView
        style={styles.flex}
        contentContainerStyle={[
          styles.body,
          step === 2 ? styles.bodyCompact : styles.bodyDefault,
        ]}
      >
        {step === 1 && <StepDiaryByChat />}
        {step === 2 && <StepPrivacy />}
        {step === 3 && <StepHabit />}
      </ScrollView>

      <View style={styles.footer}>
        <PageDots step={step} total={TOTAL_STEPS} />
        <Button
          fullWidth
          label={isLast ? '오늘 이야기 시작하기' : '다음'}
          onPress={isLast ? onFinish : () => setStep(step + 1)}
        />
      </View>
    </SafeAreaView>
  );
}

function Heading({ lines }: { lines: [string, string] }) {
  return (
    <Text style={[typography.titleLarge, styles.title]}>
      {lines[0]}
      {'\n'}
      {lines[1]}
    </Text>
  );
}

function Description({ children }: { children: string }) {
  return (
    <Text style={[typography.bodyLarge, styles.description]}>{children}</Text>
  );
}

function ExampleCard({
  children,
  variant,
}: {
  children: ReactNode;
  variant: 'chat' | 'privacy' | 'steps';
}) {
  return <View style={[styles.card, cardStyles[variant]]}>{children}</View>;
}

// 1/3 핵심 가치: 쓰지 않아도 대화만으로 일기 초안이 생김
function StepDiaryByChat() {
  return (
    <>
      <IconCircle>
        <ChatIcon28 width={28} height={28} />
      </IconCircle>
      <Heading lines={['말만 해도,', '오늘이 일기가 돼요']} />
      <Description>
        일기 쓰기 귀찮은 날에도 괜찮아요. AI와 편하게 이야기하면 대화가 일기
        초안으로 정리돼요.
      </Description>
      <View style={styles.spacer} />
      <ExampleCard variant="chat">
        <ChatBubble from="ai" text="오늘 하루는 어땠어요?" />
        <ChatBubble
          from="user"
          text="어제 수정이가 연락했어. 걔가 저번에 잡은 약속을 못 가겠대"
        />
        <View style={styles.inlineRow}>
          <PencilIcon width={14} height={14} />
          <Text style={[typography.labelMedium, styles.brandText]}>
            대화가 끝나면 이렇게 정리돼요
          </Text>
        </View>
        <View style={styles.draft}>
          <View style={styles.inlineRow}>
            <Badge label="초안" />
            <Text style={[typography.bodyStrong, styles.primaryText]}>
              미뤄진 약속
            </Text>
          </View>
          <Text style={[typography.caption, styles.secondaryText]}>
            수정이가 저번에 잡은 약속을 못 오겠다고 연락했다. 조금 서운했지만
            사정이 있었겠지 싶다.
          </Text>
        </View>
      </ExampleCard>
    </>
  );
}

// 2/3 개인정보 가림: 폰에서 먼저 가리고 AI에게는 가린 채로 전달
function StepPrivacy() {
  return (
    <>
      <IconCircle>
        <ShieldIcon width={28} height={28} />
      </IconCircle>
      <Badge label="개인정보 보호" />
      <Heading lines={['대화를 보내기 전에', '개인정보를 확인해요']} />
      <Description>
        찾아낸 이름은 ‘사람 A’처럼 바꿔요. 등록된 민감표현은 내가 고른 방식으로
        처리하고, 보내기 전 확인 화면에서 놓친 단어를 직접 가릴 수 있어요.
      </Description>
      <ExampleCard variant="privacy">
        <Text style={[typography.captionStrong, styles.tertiaryText]}>
          내가 한 말
        </Text>
        <Text style={[typography.bodyMedium, styles.primaryText]}>
          어제 수정이가 연락했어. 수정이는 저번에 잡은 약속을 못 가겠대.
        </Text>
        <Text style={[typography.captionStrong, styles.tertiaryText]}>
          AI에게 전해지는 말
        </Text>
        <View style={styles.maskedSentence}>
          {[
            '어제',
            'MASK',
            '가 연락했어.',
            'MASK',
            '는 저번에',
            '잡은 약속을',
            '못 가겠대.',
          ].map((part, i) =>
            part === 'MASK' ? (
              <MaskCover key={i} label="사람 A" />
            ) : (
              <Text key={i} style={[typography.bodyMedium, styles.primaryText]}>
                {part}
              </Text>
            ),
          )}
        </View>
        <View style={styles.samePerson}>
          <UsersIcon14 width={14} height={14} />
          <Text style={[typography.labelMedium, styles.brandText, styles.flex]}>
            같은 사람으로 확인된 이름은 같은 표시로 가려요
          </Text>
        </View>
        <View style={styles.inlineRow}>
          <LockIcon width={14} height={14} />
          <Text style={[typography.caption, styles.secondaryText, styles.flex]}>
            진짜 이름과 대응표는 이 폰 밖으로 나가지 않아요
          </Text>
        </View>
        <View style={styles.categories}>
          <Text style={[typography.labelMedium, styles.tertiaryText]}>
            가리는 항목
          </Text>
          <View style={styles.chips}>
            <MaskCover label="사람" type="PERSON" />
            <MaskCover label="기관" type="ORG" />
            <MaskCover label="전화" type="PHONE" />
            <MaskCover label="이메일" type="EMAIL" />
            <MaskCover label="주소" type="ADDRESS" />
          </View>
          <View style={styles.sensitiveChips}>
            <MaskCover label="건강" type="SENSITIVE" />
            <MaskCover label="종교" type="SENSITIVE" />
            <MaskCover label="정치 성향" type="SENSITIVE" />
            <Text style={[typography.caption, styles.tertiaryText]}>
              뜻만 남기고 바꿔요
            </Text>
          </View>
        </View>
      </ExampleCard>
    </>
  );
}

// 3/3 습관 만들기: 털어놓기 → 누구인지 확인 → 일기 확정
function StepHabit() {
  const steps = [
    {
      Icon: ChatIcon18,
      title: '털어놓기',
      caption: 'AI와 편하게 오늘 이야기를 나눠요',
    },
    {
      Icon: UsersIcon18,
      title: '누구인지 확인',
      caption: '헷갈리는 이름만 한 번 골라 주세요',
    },
    {
      Icon: BookIcon18,
      title: '일기 확정',
      caption: '초안을 다듬으면 하루가 기록돼요',
    },
  ];
  return (
    <>
      <IconCircle>
        <BookIcon28 width={28} height={28} />
      </IconCircle>
      <Heading lines={['쓰지 않아도', '하루가 쌓여요']} />
      <Description>
        대화를 마치면 초안을 살짝 다듬어 확정하세요. 매일의 대화가 나만의 기록이
        돼요.
      </Description>
      <View style={styles.spacer} />
      <ExampleCard variant="steps">
        {steps.map(({ Icon, title, caption }) => (
          <View key={title} style={styles.stepRow}>
            <IconCircle variant="step">
              <Icon width={18} height={18} />
            </IconCircle>
            <View style={styles.stepText}>
              <Text style={[typography.bodyStrong, styles.primaryText]}>
                {title}
              </Text>
              <Text style={[typography.caption, styles.secondaryText]}>
                {caption}
              </Text>
            </View>
          </View>
        ))}
      </ExampleCard>
    </>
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
  top: {
    height: 56,
    paddingHorizontal: 8,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'flex-end',
  },
  body: {
    paddingHorizontal: 24,
    paddingBottom: 8,
    alignItems: 'flex-start',
  },
  bodyDefault: {
    paddingTop: 8,
    gap: 16,
  },
  bodyCompact: {
    gap: 10,
  },
  footer: {
    paddingTop: 16,
    paddingBottom: 32,
    paddingHorizontal: 24,
    gap: 20,
    alignItems: 'center',
  },
  title: {
    color: colors.textPrimary,
  },
  description: {
    color: colors.textSecondary,
  },
  spacer: {
    height: 8,
  },
  card: {
    alignSelf: 'stretch',
    backgroundColor: colors.bgSurface,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    borderRadius: radius.r20,
  },
  primaryText: {
    color: colors.textPrimary,
  },
  secondaryText: {
    color: colors.textSecondary,
  },
  tertiaryText: {
    color: colors.textTertiary,
  },
  brandText: {
    color: colors.brandPrimary,
  },
  inlineRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  draft: {
    alignSelf: 'stretch',
    backgroundColor: colors.bgSubtle,
    borderRadius: radius.r12,
    padding: 12,
    gap: 6,
  },
  maskedSentence: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 4,
  },
  samePerson: {
    alignSelf: 'stretch',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 10,
    paddingVertical: 8,
    borderRadius: radius.r12,
    backgroundColor: colors.brandPrimaryContainer,
  },
  categories: {
    gap: 6,
  },
  chips: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    rowGap: 6,
    columnGap: 4,
  },
  sensitiveChips: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 6,
  },
  stepRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
  },
  stepText: {
    flex: 1,
    gap: 2,
  },
});

const cardStyles = StyleSheet.create({
  chat: {
    padding: 16,
    gap: 12,
  },
  privacy: {
    paddingHorizontal: 16,
    paddingVertical: 12,
    gap: 6,
  },
  steps: {
    padding: 16,
    gap: 16,
  },
});
