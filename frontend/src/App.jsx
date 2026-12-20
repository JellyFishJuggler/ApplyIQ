import { useEffect, useState } from 'react';
import Landing from './components/Landing.jsx';
import ChatScreen from './components/ChatScreen.jsx';
import { getSession } from './api.js';
import { trackPageView } from './utils/analytics.js';

export default function App() {
  const [screen, setScreen] = useState('landing');
  const [username, setUsername] = useState('');

  useEffect(() => {
    let cancelled = false;

    (async () => {
      try {
        const session = await getSession();
        if (cancelled) return;

        if (session.ok) {
          setUsername(session.data.username || '');
          setScreen('chat');
        } else if (session.status !== 401) {
          // Session check failed non-401; stay on landing, auth modal handles errors
        }
      } catch {
        // Stay on landing
      }
    })();

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const handleExpiredSession = () => endSession();
    window.addEventListener('auth:expired', handleExpiredSession);
    return () => window.removeEventListener('auth:expired', handleExpiredSession);
  }, []);

  const showChat = (name) => {
    setUsername(name);
    setScreen('chat');
    trackPageView('app');
  };

  const endSession = () => {
    setScreen('landing');
    setUsername('');
  };

  if (screen === 'chat') {
    return <ChatScreen username={username} onSessionEnd={endSession} />;
  }

  return <Landing onLoginSuccess={showChat} />;
}
