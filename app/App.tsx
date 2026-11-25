import {
  NotoSansKR_400Regular,
  NotoSansKR_500Medium,
  NotoSansKR_700Bold,
  useFonts,
} from '@expo-google-fonts/noto-sans-kr';
import { StatusBar } from 'expo-status-bar';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { ConversationStyleSheet } from './src/components/ConversationStyleSheet';
import { localId, type LocalConversation } from './src/conversation/local';
import {
  DEFAULT_STYLE,
  type ConversationStyle,
} from './src/conversation/styles';
import { ConversationListScreen } from './src/screens/ConversationListScreen';
import { ConversationScreen } from './src/screens/ConversationScreen';
import { LoginScreen } from './src/screens/LoginScreen';
import { OnboardingScreen } from './src/screens/OnboardingScreen';
import { colors } from './src/theme/tokens';

type Route = 'onboarding' | 'login' | 'home' | 'chat';

export default function App() {
  const [fontsLoaded] = useFonts({
    NotoSansKR_400Regular,
    NotoSansKR_500Medium,
    NotoSansKR_700Bold,
  });
  // 화면이 몇 개 없어서 내비게이션 라이브러리 없이 상태로 전환한다.
  // 온보딩을 봤는지는 아직 저장하지 않아 매 실행마다 온보딩부터 시작한다.
  const [route, setRoute] = useState<Route>('onboarding');
  // 대화는 서버 연결 전이라 이번 실행 동안만 메모리에 둔다.
  const [conversations, setConversations] = useState<LocalConversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [styleSheetOpen, setStyleSheetOpen] = useState(false);
  // 시트를 다시 열면 지난번에 고른 방식이 먼저 선택돼 있다(앱을 껐다 켜면 처음 값).
  const [lastStyle, setLastStyle] = useState<ConversationStyle>(DEFAULT_STYLE);
  const active = conversations.find((c) => c.id === activeId);

  const startConversation = (style: ConversationStyle) => {
    const conversation: LocalConversation = {
      id: localId('conversation'),
      startedAt: new Date(),
      style,
      messages: [],
    };
    setLastStyle(style);
    setStyleSheetOpen(false);
    setConversations((list) => [conversation, ...list]);
    setActiveId(conversation.id);
    setRoute('chat');
  };

  const sendMessage = (id: string, text: string) => {
    setConversations((list) =>
      list.map((c) =>
        c.id === id
          ? {
              ...c,
              messages: [
                ...c.messages,
                { id: localId('message'), from: 'user', text },
              ],
            }
          : c,
      ),
    );
  };

  if (!fontsLoaded) {
    return <View style={styles.loading} />;
  }

  return (
    <SafeAreaProvider>
      {route === 'onboarding' && (
        <OnboardingScreen onFinish={() => setRoute('login')} />
      )}
      {route === 'login' && <LoginScreen onLoggedIn={() => setRoute('home')} />}
      {route === 'home' && (
        <ConversationListScreen
          conversations={conversations}
          onStartNew={() => setStyleSheetOpen(true)}
          onOpen={(id) => {
            setActiveId(id);
            setRoute('chat');
          }}
        />
      )}
      {route === 'chat' && active && (
        <ConversationScreen
          conversation={active}
          onBack={() => setRoute('home')}
          onSend={(text) => sendMessage(active.id, text)}
        />
      )}
      <ConversationStyleSheet
        visible={styleSheetOpen}
        initialStyle={lastStyle}
        onCancel={() => setStyleSheetOpen(false)}
        onStart={startConversation}
      />
      <StatusBar style="dark" />
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    backgroundColor: colors.bgCanvas,
  },
});
