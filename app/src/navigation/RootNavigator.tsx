import {
  createBottomTabNavigator,
  type BottomTabNavigationProp,
} from '@react-navigation/bottom-tabs';
import {
  NavigationContainer,
  DefaultTheme,
  useFocusEffect,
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
import {
  ActivityIndicator,
  Dimensions,
  Keyboard,
  Platform,
  Text,
  View,
} from 'react-native';
import {
  SafeAreaView,
  useSafeAreaInsets,
} from 'react-native-safe-area-context';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { useAuth } from '../auth/AuthContext';
import { SignupScreen } from '../screens/SignupScreen';
import { AccountScreen } from '../screens/AccountScreen';
import {
  DiaryWorkflowProvider,
  useDiaryWorkflow,
} from '../diary/DiaryWorkflow';
import { Button } from '../components/Button';
import { TopBar } from '../components/TopBar';

import { ServerHistoryPicker } from '../components/ServerHistoryPicker';
import { BottomNav } from '../components/BottomNav';
import { ConversationStyleSheet } from '../components/ConversationStyleSheet';
import { useConversations } from '../conversation/ConversationsContext';
import { ConversationListScreen } from '../screens/ConversationListScreen';
import { ConversationScreen } from '../screens/ConversationScreen';
import { DiaryArchiveProvider, useDiaryArchive } from '../diary/DiaryArchive';
import { DiaryDetailScreen } from '../screens/DiaryDetailScreen';
import { DiaryHomeScreen } from '../screens/DiaryHomeScreen';
import { LoginScreen } from '../screens/LoginScreen';
import { OnboardingScreen } from '../screens/OnboardingScreen';
import { DevicePeople } from '../people/DevicePeople';
import { GeneralizationScreen } from '../screens/GeneralizationScreen';
import { DeviceModelsScreen } from '../screens/DeviceModelsScreen';
import { SettingsScreen } from '../screens/SettingsScreen';
import { sampleConversations, sampleDiaries } from '../dev/samples';
import type { LocalConversation } from '../conversation/local';
import { DevPreviewScreen, type DevScene } from '../dev/DevPreviewScreen';
import { DevSceneScreen } from '../dev/DevSceneScreen';
import type { DiaryEntry } from '../diary/types';
import { colors, typography } from '../theme/tokens';

// 화면 구조
// Root(스택): 온보딩 → 로그인 → Main(탭) · 설정 · 문장 추상화
// Main(탭): 대화(스택: 10 대화 목록 → 01 대화)
//          · 일기(스택: 04 모아보기·04-1 달력 → 05 일기) · 인물(07 인물 목록)
export type ChatsStackParamList = {
  ConversationList: { chooseStyle?: boolean } | undefined;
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
  DeviceModels: undefined;
  Generalization: undefined;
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
            {Platform.OS === 'android' && (
              <Root.Screen name="DeviceModels" component={DeviceModelsRoute} />
            )}
            <Root.Screen name="Account" component={AccountRoute} />
            <Root.Screen
              name="Generalization"
              component={GeneralizationRoute}
            />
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
  const demo = __DEV__;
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
      onModels={() => navigation.navigate('DeviceModels')}
      onGeneralization={() => navigation.navigate('Generalization')}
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

function DeviceModelsRoute({ navigation }: RootProps<'DeviceModels'>) {
  return <DeviceModelsScreen onBack={() => navigation.goBack()} />;
}

function GeneralizationRoute({ navigation }: RootProps<'Generalization'>) {
  return <GeneralizationScreen onBack={() => navigation.goBack()} />;
}

function MainTabs({ navigation }: RootProps<'Main'>) {
  const openSettings = () => navigation.navigate('Settings');
  const frame = useRef<View>(null);
  const [frameBottom, setFrameBottom] = useState(0);
  const [keyboard, setKeyboard] = useState(() =>
    Platform.OS === 'android' ? Keyboard.metrics() : undefined,
  );
  const insets = useSafeAreaInsets();
  const measureFrame = useCallback(() => {
    frame.current?.measureInWindow((_x, y, _width, height) => {
      setFrameBottom(y + height);
    });
  }, []);
  useEffect(() => {
    if (Platform.OS !== 'android') return;
    const shown = Keyboard.addListener('keyboardDidShow', (event) => {
      setKeyboard(event.endCoordinates);
      measureFrame();
    });
    const hidden = Keyboard.addListener('keyboardDidHide', () =>
      setKeyboard(undefined),
    );
    return () => {
      shown.remove();
      hidden.remove();
    };
  }, [measureFrame]);

  // edge-to-edge 기기에서는 창 전체가 자판 뒤에 남을 수 있다. adjustResize로
  // 이미 줄어든 창에는 여백을 중복으로 더하지 않는다.
  const keyboardTop =
    keyboard &&
    Math.min(
      keyboard.screenY,
      Dimensions.get('screen').height - insets.bottom - keyboard.height,
    );
  const keyboardOpen = !!keyboard && keyboard.height > 0;
  const overlap =
    keyboardOpen && keyboardTop !== undefined
      ? Math.max(0, frameBottom - keyboardTop)
      : 0;
  return (
    <DiaryWorkflowProvider>
      <DiaryArchiveProvider>
        <View
          ref={frame}
          collapsable={false}
          onLayout={Platform.OS === 'android' ? measureFrame : undefined}
          style={{ flex: 1, paddingBottom: overlap }}
        >
          <Tabs.Navigator
            tabBar={(props) => (keyboardOpen ? null : <BottomNav {...props} />)}
            screenOptions={noHeader}
          >
            <Tabs.Screen name="ChatsTab" component={ChatsStack} />
            <Tabs.Screen name="DiariesTab" component={DiariesStack} />
            <Tabs.Screen name="PeopleTab">
              {() => <DevicePeople onSettings={openSettings} />}
            </Tabs.Screen>
          </Tabs.Navigator>
        </View>
      </DiaryArchiveProvider>
    </DiaryWorkflowProvider>
  );
}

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
  const { refresh: refreshArchive, diaries } = useDiaryArchive();
  const { openConversation, session } = useAuth();
  const account = session?.kind === 'account';
  const [error, setError] = useState(false);
  const loadDiaries = useCallback(() => {
    let active = true;
    setError(false);
    const native =
      Platform.OS === 'android'
        ? openConversation().then((client) => {
            if (active) return refresh(client);
          })
        : Promise.resolve();
    const lists = account
      ? Promise.all([refreshArchive(), native.catch(() => {})])
      : native;
    void lists.catch(() => {
      if (active) setError(true);
    });
    return () => {
      active = false;
    };
  }, [account, openConversation, refresh, refreshArchive]);
  useFocusEffect(loadDiaries);
  return (
    <>
      {error && (
        <Button label="일기 목록 다시 불러오기" onPress={loadDiaries} />
      )}
      <DiaryHomeScreen
        entries={useDiaries(route.params?.savedId)}
        moodEntries={account ? diaries.map(({ entry }) => entry) : undefined}
        onOpen={(id) => navigation.navigate('DiaryDetail', { id })}
        onSettings={() =>
          navigation.getParent()?.getParent()?.navigate('Settings')
        }
        devSample={__DEV__ ? sample : undefined}
      />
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
  const {
    entries,
    confirm,
    generate,
    staleDraftId,
    busy,
    error,
    pendingCloseIds,
  } = useDiaryWorkflow();
  const { openConversation } = useAuth();
  const { finishDiary } = useConversations();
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
      key={entry.sourceReview?.draftId ?? entry.id}
      entry={entry}
      staleDraft={staleDraftId === entry.id}
      onReloadDraft={
        connected
          ? async () => {
              await generate(await openConversation(), entry.id, entry.date);
            }
          : undefined
      }
      busy={!!((connected && busy) || (archiveActions && archive.busy))}
      pendingClose={pendingClose}
      syncMasked={!!confirmedOrStale && !confirmedOrStale.onOriginDevice}
      error={archiveActions ? archive.error : connected ? error : undefined}
      onBack={onBack}
      manageMemory={
        !!archived ||
        (connected && entry.status === 'confirmed' && !pendingClose)
      }
      archiveRevision={confirmedOrStale?.row.revision}
      onMoodSave={
        confirmedOrStale
          ? (mood, revision) =>
              archive.setMood(confirmedOrStale.row.entry_id, revision, mood)
          : undefined
      }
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
                    finishDiary(savedId);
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

type ChatsProps<Name extends keyof ChatsStackParamList> =
  NativeStackScreenProps<ChatsStackParamList, Name>;

// 대화 탭에는 이번 실행에서 시작한 세션을 보여 준다.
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

function ConversationListRoute({
  navigation,
  route,
}: ChatsProps<'ConversationList'>) {
  const {
    lastStyle,
    start,
    startPreview,
    retry,
    openHistory,
    historyError,
    refreshList,
    conversations: deviceAndPreview,
  } = useConversations();
  const sample = useContext(ChatSample);
  const sheetOpen = route.params?.chooseStyle === true;
  const setSheetOpen = (chooseStyle: boolean) =>
    navigation.setParams({ chooseStyle });
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string>();
  const startingRef = useRef(false);
  const preview = __DEV__ && Platform.OS === 'web';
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
        onReload={historyError ? () => void refreshList() : undefined}
        onStartNew={() => {
          setStartError(undefined);
          setSheetOpen(true);
        }}
        onOpen={(id) => {
          if (
            Platform.OS === 'android' &&
            deviceAndPreview.some((c) => c.id === id && !c.preview)
          )
            void openHistory(id);
          navigation.navigate('Conversation', { id });
        }}
        onResend={(id) => void retry(id)}
        onSettings={openSettings}
        devSample={__DEV__ ? sample : undefined}
      />
      <ConversationStyleSheet
        visible={sheetOpen}
        initialStyle={lastStyle}
        starting={starting}
        error={startError}
        preview={preview}
        onCancel={() => {
          if (!startingRef.current) setSheetOpen(false);
        }}
        onStart={async (style) => {
          if (startingRef.current) return;
          startingRef.current = true;
          setStarting(true);
          setStartError(undefined);
          try {
            const id = preview ? startPreview(style) : await start(style);
            setSheetOpen(false);
            navigation.navigate('Conversation', { id });
          } catch (cause) {
            const code = cause instanceof Error ? cause.message : '';
            setStartError(
              code === 'conversation_config_missing' ||
                code === 'conversation_config_invalid'
                ? '기기의 대화 서버 연결 설정을 확인해 주세요.'
                : code === 'conversation_native_unavailable'
                  ? 'Android 개발 빌드에서 대화를 시작해 주세요.'
                  : '대화를 시작하지 못했어요. 연결을 확인한 뒤 다시 시도해 주세요.',
            );
          } finally {
            startingRef.current = false;
            setStarting(false);
          }
        }}
      />
    </>
  );
}

// 기기에서 소유한 진행 중 대화에 전송을 연결한다.
function ConversationRoute({ navigation, route }: ChatsProps<'Conversation'>) {
  const {
    conversations,
    changeStyle,
    send,
    retry,
    sendPreview,
    openHistory,
    close,
    discard,
  } = useConversations();
  const conversation = useChatList().find((c) => c.id === route.params.id);
  if (!conversation) return null;
  const mine = conversations.some((c) => c.id === conversation.id);
  const active = mine && conversation.status === 'active';
  return (
    <ConversationScreen
      conversation={conversation}
      connected={mine && !conversation.preview}
      onChangeStyle={
        active ? (style) => changeStyle(conversation.id, style) : undefined
      }
      onLoadHistory={() => void openHistory(conversation.id)}
      onEditRejected={(edit) => {
        const action = conversation.recovery;
        if (action?.kind === 'edit')
          void discard(conversation.id, action.requestId, edit);
      }}
      onRegenerate={() => {
        const action = conversation.recovery;
        if (action?.kind === 'regenerate') void retry(conversation.id, action);
      }}
      onNewConversation={() =>
        navigation.navigate('ConversationList', { chooseStyle: true })
      }
      onCloseSession={
        active && !conversation.preview
          ? () => void close(conversation.id)
          : undefined
      }
      onWrapUp={
        !conversation.changingStyle &&
        !conversation.closing &&
        !conversation.closeError &&
        !conversation.historyState &&
        active &&
        !conversation.preview &&
        !conversation.processing &&
        !conversation.pendingCount
          ? () =>
              navigation.navigate('ConversationDiary', {
                sessionId: conversation.id,
                startedAt: conversation.startedAt.toISOString(),
              })
          : undefined
      }
      onBack={() => navigation.goBack()}
      onSend={
        active && !conversation.preview
          ? (turn) => send(conversation.id, turn)
          : undefined
      }
      onRetry={
        active && !conversation.preview
          ? () => void retry(conversation.id)
          : undefined
      }
      onPreviewSend={
        active && conversation.preview
          ? (content) => sendPreview(conversation.id, content)
          : undefined
      }
      onSettings={() =>
        navigation.getParent()?.getParent()?.navigate('Settings')
      }
    />
  );
}
