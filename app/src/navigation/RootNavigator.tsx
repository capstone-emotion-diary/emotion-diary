import AsyncStorage from '@react-native-async-storage/async-storage';
import {
  createBottomTabNavigator,
  type BottomTabNavigationProp,
} from '@react-navigation/bottom-tabs';
import {
  NavigationContainer,
  DefaultTheme,
  useFocusEffect,
  useIsFocused,
  type NavigatorScreenParams,
} from '@react-navigation/native';
import {
  createNativeStackNavigator,
  type NativeStackScreenProps,
} from '@react-navigation/native-stack';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from 'react';
import { ActivityIndicator, Platform, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { readDevicePeople } from '../../modules/local-identity';
import type { PeopleEntity } from '../people/labels';
import { useAuth } from '../auth/AuthContext';

import { ServerHistoryPicker } from '../components/ServerHistoryPicker';
import { BottomNav } from '../components/BottomNav';
import { Button } from '../components/Button';
import { ConversationStyleSheet } from '../components/ConversationStyleSheet';
import { TopBar } from '../components/TopBar';
import { ConnectedConversation } from '../conversation/ConnectedConversation';
import { useConversations } from '../conversation/ConversationsContext';
import { ConversationListScreen } from '../screens/ConversationListScreen';
import { ConversationScreen } from '../screens/ConversationScreen';
import { DiaryDetailScreen } from '../screens/DiaryDetailScreen';
import { DiaryHomeScreen } from '../screens/DiaryHomeScreen';
import { AccountScreen } from '../screens/AccountScreen';
import { LoginScreen } from '../screens/LoginScreen';
import { SignupScreen } from '../screens/SignupScreen';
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
import type { ServerHistory } from '../conversation/serverHistory';
import { DevPreviewScreen, type DevScene } from '../dev/DevPreviewScreen';
import { DevSceneScreen } from '../dev/DevSceneScreen';
import type { DiaryEntry } from '../diary/types';
import { useDiaryWorkflow } from '../diary/DiaryWorkflow';
import { useDiaryArchive } from '../diary/DiaryArchive';
import { colors, typography } from '../theme/tokens';

// 화면 구조
// Root(스택): 온보딩 → 로그인 → Main(탭) · 설정 · 민감정보 처리
// Main(탭): 대화(스택: 10 대화 목록 → 01 대화)
//          · 일기(스택: 04 모아보기·04-1 달력 → 05 일기) · 인물(07 인물 목록)
export type ChatsStackParamList = {
  ConversationList: undefined;
  Conversation: { id: string };
  ConversationDiary: { sessionId: string; startedAt: string };
};

export type DiariesStackParamList = {
  DiaryHome: { savedId: string } | undefined;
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
  Signup: undefined;
  Account: undefined;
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

const onboardingKey = 'emotion-diary/onboarding/v1';

export function RootNavigator() {
  const { session } = useAuth();
  const [onboardingSeen, setOnboardingSeen] = useState<boolean>();

  useEffect(() => {
    let active = true;
    void AsyncStorage.getItem(onboardingKey)
      .then((value) => {
        if (active) setOnboardingSeen(value === 'yes');
      })
      .catch(() => {
        if (active) setOnboardingSeen(false);
      });
    return () => {
      active = false;
    };
  }, []);

  if (!session && onboardingSeen === undefined) return null;
  return (
    <NavigationContainer theme={theme}>
      <Root.Navigator screenOptions={noHeader}>
        {session ? (
          <>
            <Root.Screen name="Main" component={MainTabs} />
            <Root.Screen name="Settings" component={SettingsRoute} />
            <Root.Screen name="Account" component={AccountRoute} />
            <Root.Screen name="SensitiveInfo" component={SensitiveInfoRoute} />
            {__DEV__ && (
              <>
                <Root.Screen name="DevPreview" component={DevPreviewRoute} />
                <Root.Screen name="DevScene" component={DevSceneRoute} />
              </>
            )}
          </>
        ) : (
          <>
            {!onboardingSeen && (
              <Root.Screen name="Onboarding">
                {() => (
                  <OnboardingScreen
                    onFinish={() => {
                      setOnboardingSeen(true);
                      void AsyncStorage.setItem(onboardingKey, 'yes').catch(
                        () => {},
                      );
                    }}
                  />
                )}
              </Root.Screen>
            )}
            <Root.Screen name="Login" component={LoginRoute} />
            <Root.Screen name="Signup" component={SignupRoute} />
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

function LoginRoute({ navigation }: RootProps<'Login'>) {
  const { enterDemo } = useAuth();
  const replay =
    Platform.OS === 'web' &&
    typeof window !== 'undefined' &&
    new URLSearchParams(window.location.search).get('demo') === '1';
  const demo = replay || (__DEV__ && Platform.OS === 'android');
  return (
    <LoginScreen
      onSignup={() => navigation.navigate('Signup')}
      onEnterDemo={demo ? enterDemo : undefined}
    />
  );
}

function SignupRoute({ navigation }: RootProps<'Signup'>) {
  return <SignupScreen onBack={() => navigation.goBack()} />;
}

function AccountRoute({ navigation }: RootProps<'Account'>) {
  return <AccountScreen onBack={() => navigation.goBack()} />;
}

function SettingsRoute({ navigation }: RootProps<'Settings'>) {
  return (
    <SettingsScreen
      onBack={() => navigation.goBack()}
      onSensitive={() => navigation.navigate('SensitiveInfo')}
      onAccount={() => navigation.navigate('Account')}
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
  const { session } = useAuth();
  return (
    <Tabs.Navigator
      initialRouteName={
        Platform.OS === 'android' || session?.kind === 'account'
          ? 'DiariesTab'
          : 'ChatsTab'
      }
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

// 개발 빌드에서만 Figma 가상 예시를 켜고 끌 수 있고, 목록과 05 화면이 같은 예시를 본다.
const DiarySample = createContext({ showing: false, toggle: () => {} });

function useDiaries(recentId?: string): DiaryEntry[] {
  const { showing } = useContext(DiarySample);
  const { entries, pendingCloseIds } = useDiaryWorkflow();
  const { diaries, loaded, deletedSessions } = useDiaryArchive();
  const visible = new Map(diaries.map(({ entry }) => [entry.id, entry]));
  for (const entry of entries) {
    if (deletedSessions.has(entry.id)) continue;
    const optimistic = entry.id === recentId && !visible.has(entry.id);
    if (
      !loaded ||
      optimistic ||
      entry.status !== 'confirmed' ||
      pendingCloseIds.has(entry.id)
    )
      visible.set(entry.id, entry);
  }
  const combined = Array.from(visible.values());
  return __DEV__ && showing ? [...combined, ...sampleDiaries] : combined;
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

function DiaryHomeRoute({ navigation, route }: DiariesProps<'DiaryHome'>) {
  const sample = useContext(DiarySample);
  const { refresh } = useDiaryWorkflow();
  const { refresh: refreshArchive } = useDiaryArchive();
  const { openConversation, session } = useAuth();
  const account = session?.kind === 'account';
  const { lastStyle, start } = useConversations();
  const entries = useDiaries(route.params?.savedId);
  const android = Platform.OS === 'android';
  const [listStatus, setListStatus] = useState<'loading' | 'ready' | 'failed'>(
    android || account ? 'loading' : 'ready',
  );
  const [attempt, setAttempt] = useState(0);
  const [sheetOpen, setSheetOpen] = useState(false);

  const isFocused = useIsFocused();
  useEffect(() => {
    if ((!android && !account) || !isFocused) return;
    let active = true;
    void Promise.resolve()
      .then(async () => {
        if (!active) return;
        setListStatus('loading');
        const native = android
          ? openConversation().then(refresh)
          : Promise.resolve();
        if (account) {
          await Promise.all([refreshArchive(), native.catch(() => {})]);
        } else {
          await native;
        }
      })
      .then(() => {
        if (active) setListStatus('ready');
      })
      .catch(() => {
        if (active) setListStatus('failed');
      });
    return () => {
      active = false;
    };
  }, [
    account,
    android,
    attempt,
    isFocused,
    openConversation,
    refresh,
    refreshArchive,
  ]);

  return (
    <>
      <DiaryHomeScreen
        key={route.params?.savedId}
        savedId={route.params?.savedId}
        entries={entries}
        loading={listStatus === 'loading'}
        loadFailed={listStatus === 'failed'}
        onRetry={() => {
          setListStatus('loading');
          setAttempt((count) => count + 1);
        }}
        onOpen={(id) => navigation.navigate('DiaryDetail', { id })}
        onWrite={android ? () => setSheetOpen(true) : undefined}
        onSettings={() =>
          navigation.getParent()?.getParent()?.navigate('Settings')
        }
        devSample={__DEV__ ? sample : undefined}
      />
      {android && (
        <ConversationStyleSheet
          visible={sheetOpen}
          initialStyle={lastStyle}
          onCancel={() => setSheetOpen(false)}
          onStart={(style) => {
            const tabs =
              navigation.getParent<BottomTabNavigationProp<MainTabParamList>>();
            if (!tabs) return;
            setSheetOpen(false);
            tabs.navigate('ChatsTab', {
              screen: 'Conversation',
              params: { id: start(style) },
              initial: false,
            });
          }}
        />
      )}
    </>
  );
}

function DiaryDetailRoute({ navigation, route }: DiariesProps<'DiaryDetail'>) {
  const entry = useDiaries(route.params.id).find(
    (e) => e.id === route.params.id,
  );
  const { refreshEntry, diaries } = useDiaryArchive();
  const archiveId = diaries.find(({ entry }) => entry.id === route.params.id)
    ?.row.entry_id;
  useFocusEffect(
    useCallback(() => {
      if (archiveId) void refreshEntry(archiveId).catch(() => {});
    }, [archiveId, refreshEntry]),
  );
  if (!entry) {
    return (
      <SafeAreaView edges={['top']} style={{ flex: 1 }}>
        <TopBar title="일기" onBack={() => navigation.goBack()} />
        <Text style={[typography.bodyMedium, { padding: 24 }]}>
          이 일기를 찾을 수 없어요.
        </Text>
      </SafeAreaView>
    );
  }
  return (
    <DiaryEntryRoute
      entry={entry}
      onBack={() => navigation.goBack()}
      onSavedAndClosed={(savedId) => navigation.popTo('DiaryHome', { savedId })}
      onRegenerate={() => {
        navigation
          .getParent<BottomTabNavigationProp<MainTabParamList>>()
          ?.navigate('ChatsTab', {
            screen: 'ConversationDiary',
            params: {
              sessionId: entry.id,
              startedAt: entry.date.toISOString(),
            },
            initial: false,
          });
      }}
    />
  );
}

function DiaryEntryRoute({
  entry,
  onBack,
  onSavedAndClosed,
  onRegenerate,
}: {
  entry: DiaryEntry;
  onBack: () => void;
  onSavedAndClosed: (savedId: string) => void;
  onRegenerate?: () => void;
}) {
  const { entries, confirm, busy, error, pendingCloseIds } = useDiaryWorkflow();
  const { finishDeviceDiary } = useConversations();
  const archive = useDiaryArchive();
  const archived = archive.diaries.find(
    ({ entry: record }) => record.id === entry.id,
  );
  const focused = useRef(false);
  useFocusEffect(
    useCallback(() => {
      focused.current = true;
      return () => {
        focused.current = false;
      };
    }, []),
  );
  const connected = entries.some(({ id }) => id === entry.id);
  const pendingClose = pendingCloseIds.has(entry.id);
  const archiveActions = archived && entry.status !== 'draft' && !pendingClose;
  const confirmedOrStale = archiveActions ? archived : undefined;
  const regenerate =
    entry.status === 'stale'
      ? confirmedOrStale?.canRestoreAll && onRegenerate
      : undefined;
  return (
    <DiaryDetailScreen
      key={entry.id}
      entry={entry}
      busy={!!((connected && busy) || (archiveActions && archive.busy))}
      pendingClose={pendingClose}
      syncMasked={!!confirmedOrStale && !confirmedOrStale.onOriginDevice}
      error={archiveActions ? archive.error : connected ? error : undefined}
      onBack={onBack}
      archiveRevision={confirmedOrStale?.row.revision}
      onArchiveUpdate={
        confirmedOrStale?.canEdit
          ? (change, revision) =>
              archive.update(confirmedOrStale.row.entry_id, revision, change)
          : undefined
      }
      onArchiveDelete={
        confirmedOrStale
          ? (revision) =>
              archive
                .remove(confirmedOrStale.row.entry_id, revision)
                .then(() => {
                  if (focused.current) onBack();
                })
          : undefined
      }
      onConfirm={
        entry.status === 'stale'
          ? regenerate || undefined
          : connected
            ? (body) => {
                void confirm(entry.id, body)
                  .then((savedId) => {
                    finishDeviceDiary(savedId);
                    if (focused.current) onSavedAndClosed(savedId);
                  })
                  .catch(() => {});
              }
            : undefined
      }
    />
  );
}

function ConversationDiaryRoute({
  navigation,
  route,
}: ChatsProps<'ConversationDiary'>) {
  const { sessionId, startedAt } = route.params;
  const { entries, generate, error } = useDiaryWorkflow();
  const { openConversation } = useAuth();
  const [ready, setReady] = useState<string>();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let focused = true;
    void openConversation()
      .then((client) => {
        if (focused) return generate(client, sessionId, new Date(startedAt));
      })
      .then(() => {
        if (focused) setReady(sessionId);
      })
      .catch(() => {
        if (focused) setFailed(true);
      });
    return () => {
      focused = false;
    };
  }, [attempt, generate, openConversation, sessionId, startedAt]);

  const entry = entries.find(({ id }) => id === sessionId);
  const back = () => navigation.goBack();
  if (ready === sessionId && entry) {
    return (
      <DiaryEntryRoute
        entry={entry}
        onBack={back}
        onSavedAndClosed={(savedId) => {
          const tabs =
            navigation.getParent<BottomTabNavigationProp<MainTabParamList>>();
          navigation.popToTop();
          tabs?.navigate('DiariesTab', {
            screen: 'DiaryHome',
            params: { savedId },
            pop: true,
          });
        }}
      />
    );
  }
  return (
    <SafeAreaView edges={['top']} style={{ flex: 1 }}>
      <TopBar title="일기 완성" onBack={back} />
      <View style={{ padding: 24, gap: 16 }}>
        {failed ? (
          <>
            <Text accessibilityRole="alert" style={typography.bodyMedium}>
              {error ?? '일기를 불러오지 못했어요. 다시 시도해 주세요.'}
            </Text>
            <Button
              label="다시 시도"
              onPress={() => {
                setFailed(false);
                setAttempt((count) => count + 1);
              }}
            />
          </>
        ) : (
          <>
            <ActivityIndicator color={colors.brandPrimary} />
            <Text
              accessibilityLiveRegion="polite"
              style={typography.bodyMedium}
            >
              오늘의 대화로 일기를 만들고 있어요.
            </Text>
          </>
        )}
      </View>
    </SafeAreaView>
  );
}

function PeopleRoute({ onSettings }: { onSettings: () => void }) {
  const { session } = useAuth();
  const { browserIdentity } = useDiaryArchive();
  const [showSample, setShowSample] = useState(false);
  const [devicePeople, setDevicePeople] = useState<PeopleEntity[]>([]);
  const [readStatus, setReadStatus] = useState<'loading' | 'ready' | 'failed'>(
    'loading',
  );
  const [attempt, setAttempt] = useState(0);
  const account = session?.kind === 'account' ? session : undefined;
  const isFocused = useIsFocused();
  useEffect(() => {
    if (!isFocused || Platform.OS !== 'android' || !account) return;
    let active = true;
    void readDevicePeople(account.server, account.user.id).then(
      (rows) => {
        if (!active) return;
        setDevicePeople(rows);
        setReadStatus('ready');
      },
      () => {
        if (active) setReadStatus('failed');
      },
    );
    return () => {
      active = false;
    };
  }, [account, attempt, isFocused]);

  const showDemo = __DEV__ && !account;
  return (
    <PeopleScreen
      entities={
        showDemo && showSample
          ? samplePeople
          : (browserIdentity?.people ?? devicePeople)
      }
      status={Platform.OS === 'android' && account ? readStatus : 'ready'}
      onRetry={() => {
        setReadStatus('loading');
        setAttempt((count) => count + 1);
      }}
      browserIdentity={browserIdentity?.available === true}
      onSettings={onSettings}
      devSample={
        showDemo
          ? { showing: showSample, toggle: () => setShowSample((v) => !v) }
          : undefined
      }
    />
  );
}

type ChatsProps<Name extends keyof ChatsStackParamList> =
  NativeStackScreenProps<ChatsStackParamList, Name>;

// 대화 탭. 화면의 대화 목록은 이번 실행에서 시작한 항목을 표시한다.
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
        <Chats.Screen
          name="ConversationDiary"
          component={ConversationDiaryRoute}
        />
      </Chats.Navigator>
    </ChatSample.Provider>
  );
}

function ConversationListRoute({ navigation }: ChatsProps<'ConversationList'>) {
  const { lastStyle, start } = useConversations();
  const sample = useContext(ChatSample);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [history, setHistory] = useState<ServerHistory>();
  const [showHistoryDiary, setShowHistoryDiary] = useState(false);
  const conversations = useChatList();
  const openSettings = () =>
    navigation.getParent()?.getParent()?.navigate('Settings');
  if (showHistoryDiary && history?.diary)
    return (
      <DiaryDetailScreen
        entry={history.diary}
        imported
        onBack={() => setShowHistoryDiary(false)}
      />
    );
  if (history)
    return (
      <ConversationScreen
        conversation={history.conversation}
        serverHistory
        onBack={() => setHistory(undefined)}
        onSettings={openSettings}
        onOpenDiary={
          history.diary ? () => setShowHistoryDiary(true) : undefined
        }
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

function ConversationRoute({ navigation, route }: ChatsProps<'Conversation'>) {
  const { conversations, send, deviceConversations } = useConversations();
  const { savedDiarySources } = useDiaryWorkflow();
  const { diaries } = useDiaryArchive();
  const entries = useDiaries();
  const conversation = useChatList().find((c) => c.id === route.params.id);
  if (!conversation) return null;
  const canSend =
    conversations.some((c) => c.id === conversation.id) &&
    conversation.status === 'active';
  const onBack = () => navigation.goBack();
  const onSettings = () =>
    navigation.getParent()?.getParent()?.navigate('Settings');
  const openDiary = (id: string) =>
    navigation
      .getParent<BottomTabNavigationProp<MainTabParamList>>()
      ?.navigate('DiariesTab', {
        screen: 'DiaryDetail',
        params: { id },
        initial: false,
      });
  const ownDiary = entries.find(
    (entry) => entry.id === deviceConversations[conversation.id]?.sessionId,
  );
  const memoryDiaryAction = (ids: string[]) => {
    for (const id of ids) {
      const diaryId =
        diaries.find(({ row }) => row.entry_id === id)?.entry.id ??
        savedDiarySources.get(id);
      if (diaryId && entries.some((entry) => entry.id === diaryId))
        return () => openDiary(diaryId);
    }
    return undefined;
  };

  if (Platform.OS === 'android' && canSend) {
    return (
      <ConnectedConversation
        conversation={conversation}
        onBack={onBack}
        onSettings={onSettings}
        memoryDiaryAction={memoryDiaryAction}
        onWrapUp={(sessionId) =>
          navigation.navigate('ConversationDiary', {
            sessionId,
            startedAt: conversation.startedAt.toISOString(),
          })
        }
      />
    );
  }

  return (
    <ConversationScreen
      conversation={conversation}
      onBack={onBack}
      onSend={canSend ? (content) => send(conversation.id, content) : undefined}
      onSettings={onSettings}
      memoryDiaryAction={memoryDiaryAction}
      onOpenDiary={
        conversation.status === 'closed' && ownDiary
          ? () => openDiary(ownDiary.id)
          : undefined
      }
    />
  );
}
