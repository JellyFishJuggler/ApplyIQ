import React, { useState } from 'react';
import { GoogleLogin, useGoogleOAuth } from '@react-oauth/google';
import { login, signup, loginWithGoogle } from '../api.js';
import { trackEvent } from '../utils/analytics.js';

export default function AuthScreen({
  notice,
  setNotice,
  onLoginSuccess,
  onShowOtp,
}) {
  const [tab, setTab] = useState('login');
  const [loginUsername, setLoginUsername] = useState('');
  const [loginPassword, setLoginPassword] = useState('');
  const [signupUsername, setSignupUsername] = useState('');
  const [signupMail, setSignupMail] = useState('');
  const [signupPassword, setSignupPassword] = useState('');
  const [signupPending, setSignupPending] = useState(false);
  const { clientId } = useGoogleOAuth();

  const showMessage = (text, isSuccess = false) => {
    setNotice({ text, success: isSuccess });
  };

  const switchTab = (nextTab) => {
    showMessage('');
    setTab(nextTab);
    trackEvent('landing_cta_click', { type: nextTab });
  };

  const handleGoogleSuccess = async ({ credential }) => {
    try {
      const { ok, data } = await loginWithGoogle(credential);
      if (ok && data.login === 'success') {
        onLoginSuccess(data.username);
        trackEvent('login_success');
      } else {
        showMessage(data.detail || data.error || 'Google sign-in failed.');
      }
    } catch {
      showMessage('Server error or connection failed.');
    }
  };

  const handleLogin = async (event) => {
    event.preventDefault();

    try {
      const { data } = await login(loginUsername, loginPassword);
      if (data.login === 'success') {
        onLoginSuccess(data.username || loginUsername);
        trackEvent('login_success');
      } else if (data.error === 'Please verify your account first.') {
        onShowOtp(loginUsername);
      } else {
        showMessage(data.error || data.detail || 'Login failed.');
      }
    } catch {
      showMessage('Server error or connection failed.');
    }
  };

  const handleSignup = async (event) => {
    event.preventDefault();
    if (signupPending) return;
    setSignupPending(true);
    trackEvent('signup_started');

    try {
      const { data } = await signup(signupUsername, signupPassword, signupMail);
      if (data.signin === 'success') {
        onShowOtp(signupUsername.trim());
      } else {
        showMessage(data.error || data.detail || 'Signup failed.');
      }
    } catch {
      showMessage('Server error or connection failed.');
    } finally {
      setSignupPending(false);
    }
  };

  const handleVerifyExisting = () => {
    const username = signupUsername.trim();
    if (!username) {
      showMessage('Enter the account username before opening OTP verification.');
      return;
    }
    onShowOtp(username);
  };

  return (
    <div className="container" id="auth-container">
      <div className="auth-card">
        <div className="auth-brand">Holkar</div>
        <h2 className="serif-accent">
          Your job search, <em>organized.</em>
        </h2>
        <p className="subtitle">
          Track your applications, sync your inbox, and chat with your
          resume — all in one place.
        </p>

        <div className="tab" role="tablist" aria-label="Auth mode">
          <button
            type="button"
            id="login-tab"
            role="tab"
            aria-selected={tab === 'login'}
            className={tab === 'login' ? 'active' : ''}
            onClick={() => switchTab('login')}
          >
            Login
          </button>
          <button
            type="button"
            id="signup-tab"
            role="tab"
            aria-selected={tab === 'signup'}
            className={tab === 'signup' ? 'active' : ''}
            onClick={() => switchTab('signup')}
          >
            Sign Up
          </button>
        </div>

        <form
          id="login-form"
          className={tab === 'login' ? '' : 'hidden'}
          onSubmit={handleLogin}
          noValidate
        >
          <input
            type="text"
            id="login-username"
            placeholder="Username"
            autoComplete="username"
            value={loginUsername}
            onChange={(event) => setLoginUsername(event.target.value)}
          />
          <input
            type="password"
            id="login-password"
            placeholder="Password"
            autoComplete="current-password"
            value={loginPassword}
            onChange={(event) => setLoginPassword(event.target.value)}
          />
          <button className="submit-btn" type="submit">
            Login
          </button>
        </form>

        <form
          id="signup-form"
          className={tab === 'signup' ? '' : 'hidden'}
          onSubmit={handleSignup}
          noValidate
        >
          <input
            type="text"
            id="signup-username"
            placeholder="Username"
            value={signupUsername}
            onChange={(event) => setSignupUsername(event.target.value)}
          />
          <input
            type="email"
            id="signup-mail"
            placeholder="Email"
            value={signupMail}
            onChange={(event) => setSignupMail(event.target.value)}
          />
          <input
            type="password"
            id="signup-password"
            placeholder="Password"
            value={signupPassword}
            onChange={(event) => setSignupPassword(event.target.value)}
          />
          <button className="submit-btn" type="submit" disabled={signupPending}>
            {signupPending ? 'Sending code…' : 'Create Account'}
          </button>
          <button
            className="submit-btn secondary-btn"
            type="button"
            onClick={handleVerifyExisting}
          >
            Verify Existing Account
          </button>
        </form>

        {clientId && (
          <>
            <div className="google-divider">
              <span>Or</span>
            </div>
            <div className="google-login">
              <div className="google-login-button">
                <GoogleLogin
                  onSuccess={handleGoogleSuccess}
                  onError={() => showMessage('Google sign-in failed.')}
                  theme="outline"
                  size="large"
                  type="icon"
                  shape="circle"
                />
                <img
                  className="google-logo-overlay"
                  src={`${import.meta.env.BASE_URL}google-logo.svg`}
                  alt=""
                  aria-hidden="true"
                />
              </div>
            </div>
          </>
        )}

        <div id="message" className={notice.success ? 'success' : ''}>
          {notice.text}
        </div>
        <p className="auth-footer">This site uses Google Analytics to count visits.</p>
      </div>
    </div>
  );
}
