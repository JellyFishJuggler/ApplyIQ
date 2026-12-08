import { useEffect, useState } from 'react';
import AuthScreen from './components/AuthScreen.jsx';
import OtpScreen from './components/OtpScreen.jsx';
import ChatScreen from './components/ChatScreen.jsx';
import { getSession } from './api.js';

const EMPTY_NOTICE = { text: '', success: false };

export default function App() {
  const [screen, setScreen] = useState('auth');
  const [username, setUsername] = useState('');
  const [pendingUsername, setPendingUsername] = useState('');
  const [authNotice, setAuthNotice] = useState(EMPTY_NOTICE);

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
          setAuthNotice({
            text: 'Could not verify your session. Check the server connection.',
            success: false,
          });
        }
      } catch {
        if (!cancelled) {
          setAuthNotice({
            text: 'Could not verify your session. Check the server connection.',
            success: false,
          });
        }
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
    setPendingUsername('');
    setAuthNotice(EMPTY_NOTICE);
    setScreen('chat');
  };

  const showOtp = (name) => {
    setPendingUsername(name);
    setScreen('otp');
  };

  const backToAuth = () => {
    setScreen('auth');
    setAuthNotice(EMPTY_NOTICE);
  };

  const endSession = ({ message = '', success = false } = {}) => {
    setScreen('auth');
    setUsername('');
    setPendingUsername('');
    setAuthNotice({ text: message, success });
  };

  if (screen === 'chat') {
    return <ChatScreen username={username} onSessionEnd={endSession} />;
  }

  if (screen === 'otp') {
    return (
      <OtpScreen
        username={pendingUsername}
        onBack={backToAuth}
        onVerified={showChat}
      />
    );
  }

  return (
    <AuthScreen
      notice={authNotice}
      setNotice={setAuthNotice}
      onLoginSuccess={showChat}
      onShowOtp={showOtp}
    />
  );
}
