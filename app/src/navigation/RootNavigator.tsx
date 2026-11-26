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
import { createContext, useContext, useState } from 'react';

import { ServerHistoryPicker } from '../components/ServerHistoryPicker';
import { BottomNav } from '../components/BottomNav';
import { ConversationStyleSheet } from '../components/ConversationStyleSheet';
import { useConversations } from '../conversation/ConversationsContext';
import { ConversationListScreen } from '../screens/ConversationListScreen';
import { ConversationScreen } from '../screens/ConversationScreen';
import { DiaryDetailScreen } from '../screens/DiaryDetailScreen';
import { DiaryHomeScreen } from '../screens/DiaryHomeScreen';
import { LoginScreen } from '../screens/LoginScreen';
import { OnboardingScreen } from '../screens/OnboardingScreen';
import { PeopleScreen } from '../screens/PeopleScreen';
import { SensitiveInfoScreen } from '../screens/SensitiveInfoScreen';
import { SettingsScreen } from '../screens/SettingsScreen';
import {
  sampleConversations,
  sampleDiaries,
  samplePeople,
} from '../dev/samples';
import type { LocalConversation } from '../conversation/local';
import { DevPreviewScreen, type DevScene } from '../dev/DevPreviewScreen';
import { DevSceneScreen } from '../dev/DevSceneScreen';
import type { DiaryEntry } from '../diary/types';
import { colors } from '../theme/tokens';

// 화면 구조
// Root(스택): 온보딩 → 로그인 → Main(탭) · 설정 · 민감정보 처리
// Main(탭): 대화(스택: 10 대화 목록 → 01 대화)
//          · 일기(스택: 04 모아보기·04-1 달력 → 05 일기) · 인물(07 인물 목록)
export type ChatsStackParamList = {
  ConversationList: undefined;
  Conversation: { id: string };
};

export type DiariesStackParamList = {
  DiaryHome: undefined;
  DiaryDetail: { id: string };
};

export type MainTabParamList = {
  ChatsTab: NavigatorScreenParams<ChatsStackParamList>;
  DiariesTab: NavigatorScreenParams<DiariesStackParamList>;
  PeopleTab: undefined;
};

export type RootStackParamList = {
  Onboarding: undefined;
  Login: undefined;
  Main: NavigatorScreenParams<MainTabParamList>;
  Settings: undefined;
  SensitiveInfo: undefined;
  // 개발 빌드 전용 화면
  DevPreview: undefined;
  DevScene: { scene: DevScene };
};

const Root = createNativeStackNavigator<RootStackParamList>();
const Tabs = createBottomTabNavigator<MainTabParamList>();
const Chats = createNativeStackNavigator<ChatsStackParamList>();
const Diaries = createNativeStackNavigator<DiariesStackParamList>();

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
        {__DEV__ && (
          <>
            <Root.Screen name="DevPreview" component={DevPreviewRoute} />
            <Root.Screen name="DevScene" component={DevSceneRoute} />
          </>
        )}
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
      onDevPreview={
        __DEV__ ? () => navigation.navigate('DevPreview') : undefined
      }
    />
  );
}

function DevPreviewRoute({ navigation }: RootProps<'DevPreview'>) {
  return (
    <DevPreviewScreen
      onBack={() => navigation.goBack()}
      onOpen={(scene) => navigation.navigate('DevScene', { scene })}
    />
  );
}

function DevSceneRoute({ navigation, route }: RootProps<'DevScene'>) {
  return (
    <DevSceneScreen
      scene={route.params.scene}
      onBack={() => navigation.goBack()}
      onSettings={() => navigation.navigate('Settings')}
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
      <Tabs.Screen name="DiariesTab" component={DiariesStack} />
      <Tabs.Screen name="PeopleTab">
        {() => <PeopleRoute onSettings={openSettings} />}
      </Tabs.Screen>
    </Tabs.Navigator>
  );
}

// 일기 탭. 서버 일기 API와 연결되기 전이라 실제 목록은 비어 있다.
// 개발 빌드에서만 Figma 가상 예시를 켜고 끌 수 있고, 목록과 05 화면이 같은 예시를 본다.
const DiarySample = createContext({ showing: false, toggle: () => {} });

function useDiaries(): DiaryEntry[] {
  const { showing } = useContext(DiarySample);
  return __DEV__ && showing ? sampleDiaries : [];
}

type DiariesProps<Name extends keyof DiariesStackParamList> =
  NativeStackScreenProps<DiariesStackParamList, Name>;

function DiariesStack() {
  const [showing, setShowing] = useState(false);
  return (
    <DiarySample.Provider
      value={{ showing, toggle: () => setShowing((v) => !v) }}
    >
      <Diaries.Navigator screenOptions={noHeader}>
        <Diaries.Screen name="DiaryHome" component={DiaryHomeRoute} />
        <Diaries.Screen name="DiaryDetail" component={DiaryDetailRoute} />
      </Diaries.Navigator>
    </DiarySample.Provider>
  );
}

function DiaryHomeRoute({ navigation }: DiariesProps<'DiaryHome'>) {
  const sample = useContext(DiarySample);
  return (
    <DiaryHomeScreen
      entries={useDiaries()}
      onOpen={(id) => navigation.navigate('DiaryDetail', { id })}
      onSettings={() =>
        navigation.getParent()?.getParent()?.navigate('Settings')
      }
      devSample={__DEV__ ? sample : undefined}
    />
  );
}

// 확정은 서버 연결 전이라 onConfirm을 넘기지 않는다(화면에서 준비 중).
function DiaryDetailRoute({ navigation, route }: DiariesProps<'DiaryDetail'>) {
  const entry = useDiaries().find((e) => e.id === route.params.id);
  if (!entry) return null;
  return <DiaryDetailScreen entry={entry} onBack={() => navigation.goBack()} />;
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

// 대화 탭. 실제 대화는 이번 실행에서 시작한 것만 있다(서버 연결 전).
// 개발 빌드에서만 Figma 가상 예시(진행 중 1개 + 끝난 대화 3개)를 목록 뒤에 붙인다.
const ChatSample = createContext({ showing: false, toggle: () => {} });

function useChatList(): LocalConversation[] {
  const { conversations } = useConversations();
  const { showing } = useContext(ChatSample);
  return __DEV__ && showing
    ? [...conversations, ...sampleConversations]
    : conversations;
}

function ChatsStack() {
  const [showing, setShowing] = useState(false);
  return (
    <ChatSample.Provider
      value={{ showing, toggle: () => setShowing((v) => !v) }}
    >
      <Chats.Navigator screenOptions={noHeader}>
        <Chats.Screen
          name="ConversationList"
          component={ConversationListRoute}
        />
        <Chats.Screen name="Conversation" component={ConversationRoute} />
      </Chats.Navigator>
    </ChatSample.Provider>
  );
}

function ConversationListRoute({ navigation }: ChatsProps<'ConversationList'>) {
  const { lastStyle, start } = useConversations();
  const sample = useContext(ChatSample);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [history, setHistory] = useState<LocalConversation>();
  const conversations = useChatList();
  const openSettings = () =>
    navigation.getParent()?.getParent()?.navigate('Settings');
  if (history)
    return (
      <ConversationScreen
        conversation={history}
        serverHistory
        onBack={() => setHistory(undefined)}
        onSettings={openSettings}
      />
    );
  return (
    <>
      <ConversationListScreen
        conversations={conversations}
        historyPicker={<ServerHistoryPicker onOpen={setHistory} />}
        onStartNew={() => setSheetOpen(true)}
        onOpen={(id) => navigation.navigate('Conversation', { id })}
        onSettings={openSettings}
        devSample={__DEV__ ? sample : undefined}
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

// 보내기는 이번 실행에서 시작한 진행 중 대화에만 연결한다(개발용 예시·끝난 대화 제외).
function ConversationRoute({ navigation, route }: ChatsProps<'Conversation'>) {
  const { conversations, send } = useConversations();
  const conversation = useChatList().find((c) => c.id === route.params.id);
  if (!conversation) return null;
  const mine = conversations.some((c) => c.id === conversation.id);
  return (
    <ConversationScreen
      conversation={conversation}
      onBack={() => navigation.goBack()}
      onSend={
        mine && conversation.status === 'active'
          ? (content) => send(conversation.id, content)
          : undefined
      }
      onSettings={() =>
        navigation.getParent()?.getParent()?.navigate('Settings')
      }
    />
  );
}
