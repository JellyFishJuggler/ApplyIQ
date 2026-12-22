import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { GoogleOAuthProvider } from '@react-oauth/google';
import App from './App.jsx';
import { getConfig } from './api.js';
import { initAnalytics } from './utils/analytics.js';
import './styles.css';

async function bootstrap() {
  initAnalytics();

  let clientId = import.meta.env.VITE_GOOGLE_CLIENT_ID || '';
  try {
    const { data } = await getConfig();
    clientId = data.google_client_id || clientId;
  } catch {
    // Fall back to the build-time env var when /config is unavailable.
  }

  createRoot(document.getElementById('root')).render(
    <StrictMode>
      <GoogleOAuthProvider clientId={clientId}>
        <App />
      </GoogleOAuthProvider>
    </StrictMode>,
  );
}

bootstrap();
