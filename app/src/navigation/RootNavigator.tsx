import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import {
  NavigationContainer,
  DefaultTheme,
  type NavigatorScreenParams,
} from '@react-navigation/native';
import {
  createNativeStackNavigator,
  type NativeStackScreenProps,
} from '@react-navigation/native-stack';
import { useState } from 'react';

import { BottomNav } from '../components/BottomNav';
import { ConversationStyleSheet } from '../components/ConversationStyleSheet';
import { useConversations } from '../conversation/ConversationsContext';
import { ComingSoonScreen } from '../screens/ComingSoonScreen';
import { ConversationListScreen } from '../screens/ConversationListScreen';
import { ConversationScreen } from '../screens/ConversationScreen';
import { LoginScreen } from '../screens/LoginScreen';
import { OnboardingScreen } from '../screens/OnboardingScreen';
import { PeopleScreen } from '../screens/PeopleScreen';
import { SensitiveInfoScreen } from '../screens/SensitiveInfoScreen';
import { SettingsScreen } from '../screens/SettingsScreen';
import { samplePeople } from '../dev/samples';
import { colors } from '../theme/tokens';

// 화면 구조
// Root(스택): 온보딩 → 로그인 → Main(탭) · 설정 · 민감정보 처리
// Main(탭): 대화(스택: 10 대화 목록 → 01 대화) · 일기 · 인물(07 인물 목록)
export type ChatsStackParamList = {
  ConversationList: undefined;
  Conversation: { id: string };
};

export type MainTabParamList = {
  ChatsTab: NavigatorScreenParams<ChatsStackParamList>;
  DiariesTab: undefined;
  PeopleTab: undefined;
};

export type RootStackParamList = {
  Onboarding: undefined;
  Login: undefined;
  Main: NavigatorScreenParams<MainTabParamList>;
  Settings: undefined;
  SensitiveInfo: undefined;
};

const Root = createNativeStackNavigator<RootStackParamList>();
const Tabs = createBottomTabNavigator<MainTabParamList>();
const Chats = createNativeStackNavigator<ChatsStackParamList>();

// 화면마다 직접 TopBar를 그리므로 기본 헤더는 끈다.
const noHeader = { headerShown: false } as const;

const theme = {
  ...DefaultTheme,
  colors: { ...DefaultTheme.colors, background: colors.bgCanvas },
};

export function RootNavigator() {
  return (
    <NavigationContainer theme={theme}>
      <Root.Navigator screenOptions={noHeader}>
        <Root.Screen name="Onboarding" component={OnboardingRoute} />
        <Root.Screen name="Login" component={LoginRoute} />
        <Root.Screen name="Main" component={MainTabs} />
        <Root.Screen name="Settings" component={SettingsRoute} />
        <Root.Screen name="SensitiveInfo" component={SensitiveInfoRoute} />
      </Root.Navigator>
    </NavigationContainer>
  );
}

type RootProps<Name extends keyof RootStackParamList> = NativeStackScreenProps<
  RootStackParamList,
  Name
>;

function OnboardingRoute({ navigation }: RootProps<'Onboarding'>) {
  return <OnboardingScreen onFinish={() => navigation.replace('Login')} />;
}

// 로그인 뒤에는 뒤로가기로 로그인 화면에 돌아오지 않게 기록을 새로 쓴다.
function LoginRoute({ navigation }: RootProps<'Login'>) {
  return (
    <LoginScreen
      onLoggedIn={() =>
        navigation.reset({ index: 0, routes: [{ name: 'Main' }] })
      }
    />
  );
}

function SettingsRoute({ navigation }: RootProps<'Settings'>) {
  return (
    <SettingsScreen
      onBack={() => navigation.goBack()}
      onSensitive={() => navigation.navigate('SensitiveInfo')}
    />
  );
}

function SensitiveInfoRoute({ navigation }: RootProps<'SensitiveInfo'>) {
  return <SensitiveInfoScreen onBack={() => navigation.goBack()} />;
}

function MainTabs({ navigation }: RootProps<'Main'>) {
  const openSettings = () => navigation.navigate('Settings');
  return (
    <Tabs.Navigator
      tabBar={(props) => <BottomNav {...props} />}
      screenOptions={{ ...noHeader, tabBarHideOnKeyboard: true }}
    >
      <Tabs.Screen name="ChatsTab" component={ChatsStack} />
      <Tabs.Screen name="DiariesTab">
        {() => (
          <ComingSoonScreen
            title="일기"
            message="일기 목록은 준비 중이에요."
            onSettings={openSettings}
          />
        )}
      </Tabs.Screen>
      <Tabs.Screen name="PeopleTab">
        {() => <PeopleRoute onSettings={openSettings} />}
      </Tabs.Screen>
    </Tabs.Navigator>
  );
}

// 07 인물 목록. 마스킹 모듈의 대응표와 연결되기 전이라 실제 목록은 비어 있다.
// 개발 빌드에서만 Figma 가상 예시를 켜고 끌 수 있다.
function PeopleRoute({ onSettings }: { onSettings: () => void }) {
  const [showSample, setShowSample] = useState(false);
  return (
    <PeopleScreen
      entities={__DEV__ && showSample ? samplePeople : []}
      onSettings={onSettings}
      devSample={
        __DEV__
          ? { showing: showSample, toggle: () => setShowSample((v) => !v) }
          : undefined
      }
    />
  );
}

type ChatsProps<Name extends keyof ChatsStackParamList> =
  NativeStackScreenProps<ChatsStackParamList, Name>;

function ChatsStack() {
  return (
    <Chats.Navigator screenOptions={noHeader}>
      <Chats.Screen name="ConversationList" component={ConversationListRoute} />
      <Chats.Screen name="Conversation" component={ConversationRoute} />
    </Chats.Navigator>
  );
}

function ConversationListRoute({ navigation }: ChatsProps<'ConversationList'>) {
  const { conversations, lastStyle, start } = useConversations();
  const [sheetOpen, setSheetOpen] = useState(false);
  return (
    <>
      <ConversationListScreen
        conversations={conversations}
        onStartNew={() => setSheetOpen(true)}
        onOpen={(id) => navigation.navigate('Conversation', { id })}
        onSettings={() =>
          navigation.getParent()?.getParent()?.navigate('Settings')
        }
      />
      <ConversationStyleSheet
        visible={sheetOpen}
        initialStyle={lastStyle}
        onCancel={() => setSheetOpen(false)}
        onStart={(style) => {
          setSheetOpen(false);
          navigation.navigate('Conversation', { id: start(style) });
        }}
      />
    </>
  );
}

function ConversationRoute({ navigation, route }: ChatsProps<'Conversation'>) {
  const { conversations, send } = useConversations();
  const conversation = conversations.find((c) => c.id === route.params.id);
  if (!conversation) return null;
  return (
    <ConversationScreen
      conversation={conversation}
      onBack={() => navigation.goBack()}
      onSend={(text) => send(conversation.id, text)}
      onSettings={() =>
        navigation.getParent()?.getParent()?.navigate('Settings')
      }
    />
  );
}
