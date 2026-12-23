/* Landing page — marketing shell shown when there is no session.
 * Log in / Sign up open the existing AuthScreen in a modal.
 */
import React, { useState, Suspense, useEffect } from 'react';
import { trackEvent, trackPageView } from '../utils/analytics.js';
import AuthScreen from './AuthScreen.jsx';
import OtpScreen from './OtpScreen.jsx';
const DemoWindow = React.lazy(() => import('./demo/DemoWindow.jsx'));

export default function Landing({ onLoginSuccess }) {
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authMode, setAuthMode] = useState('login');
  const [authNotice, setAuthNotice] = useState({ text: '', success: false });
  const [otpUsername, setOtpUsername] = useState('');

  useEffect(() => {
    trackPageView('landing');
  }, []);

  const openLogin = () => {
    trackEvent('landing_cta_click', { type: 'login' });
    trackPageView('auth');
    setAuthMode('login');
    setAuthNotice({ text: '', success: false });
    setOtpUsername('');
    setAuthModalOpen(true);
  };

  const openSignup = () => {
    trackEvent('landing_cta_click', { type: 'signup' });
    trackPageView('auth');
    setAuthMode('signup');
    setAuthNotice({ text: '', success: false });
    setOtpUsername('');
    setAuthModalOpen(true);
  };

  const handleLoginSuccess = (username) => {
    setAuthModalOpen(false);
    onLoginSuccess(username);
  };

  const handleOtpBack = () => {
    setAuthMode('login');
    setOtpUsername('');
  };

  const handleOtpVerified = (username) => {
    setAuthModalOpen(false);
    onLoginSuccess(username);
  };

  return (
    <div className="landing-page">
      <nav className="landing-nav">
        <div className="nav-brand" onClick={openLogin} role="button" tabIndex={0}>
          Holkar
        </div>
        <div className="nav-links">
          <a href="#demo" className="nav-link">Demo</a>
          <a href="#how" className="nav-link">How it works</a>
          <a href="#features" className="nav-link">Features</a>
        </div>
        <div className="nav-actions">
          <a
            href="#"
            className="nav-text-link"
            onClick={(e) => { e.preventDefault(); openLogin(); }}
          >
            Log in
          </a>
          <button
            className="btn btn-primary"
            onClick={(e) => { e.preventDefault(); openSignup(); }}
          >
            Sign up
          </button>
        </div>
      </nav>

      <main className="landing-main">
        {/* Hero */}
        <section className="hero-section" id="hero">
          <div className="hero-content">
            <span className="hero-label">AI JOB SEARCH WORKSPACE · NAMED AFTER AHILYA BAI HOLKAR</span>
            <h1 className="hero-title serif-accent">
              Your job search, <em>organized.</em>
            </h1>
            <p className="hero-subtext">
              Holkar helps you track every application, sync replies from your inbox, and chat
              with your resume and job descriptions.
            </p>
            <div className="hero-actions">
              <button
                className="btn btn-primary hero-btn-primary"
                onClick={(e) => {
                  e.preventDefault();
                  document.getElementById('demo')?.scrollIntoView({ behavior: 'smooth' });
                }}
              >
                Try the demo
              </button>
              <a
                href="#"
                className="btn hero-btn-secondary"
                onClick={(e) => { e.preventDefault(); openLogin(); }}
              >
                Log in
              </a>
            </div>
            <p className="hero-line">
              Built with FastAPI, LangGraph, Gemini and Postgres
            </p>
          </div>
        </section>

        {/* Demo window */}
        <section className="demo-section" id="demo">
          <div className="demo-wrapper">
            <Suspense fallback={null}>
              <DemoWindow onSignup={openSignup} />
            </Suspense>
          </div>
        </section>

        {/* Features */}
        <section className="features-section" id="features">
          <div className="section-header">
            <span className="section-label">Features</span>
            <h2 className="section-title serif-accent">
              Everything you need to <em>land.</em>
            </h2>
          </div>
          <div className="features-grid">
            <FeatureCard
              icon="sync"
              title="Inbox sync"
              desc="Replies update your tracker automatically."
            />
            <FeatureCard
              icon="query_stats"
              title="Ask your data"
              desc="Chat over applications, resume and job descriptions."
            />
            <FeatureCard
              icon="download"
              title="Charts & export"
              desc="Status charts and CSV export."
            />
          </div>
        </section>

        {/* How it works */}
        <section className="how-section" id="how">
          <div className="section-header">
            <span className="section-label">How it works</span>
            <h2 className="section-title serif-accent">
              From first application to <em>offer.</em>
            </h2>
          </div>
          <ol className="how-list">
            <HowStep
              number="01"
              title="Track Applications"
              desc="Log every application manually in your tracker."
            />
            <HowStep
              number="02"
              title="Upload resume and job descriptions"
              desc="Add your documents so the assistant can chat over them."
            />
            <HowStep
              number="03"
              title="Track and chat"
              desc="Log applications and ask your data anything."
            />
            <HowStep
              number="04"
              title="Follow up on time"
              desc="Never miss a deadline or a reply again."
            />
          </ol>
        </section>

        {/* CTA */}
        <section className="cta-section">
          <div className="cta-card">
            <h2 className="cta-title serif-accent">
              Ready to get <em>organized?</em>
            </h2>
            <div className="cta-actions">
              <button className="btn btn-primary" onClick={openSignup}>
                Sign up
              </button>
              <a
                href="#"
                className="btn cta-btn-secondary"
                onClick={(e) => { e.preventDefault(); openLogin(); }}
              >
                Log in
              </a>
            </div>
          </div>
        </section>

        {/* Footer */}
        <footer className="landing-footer">
          <div className="footer-content">
            <div className="footer-brand">
              <div className="footer-logo">Holkar</div>
              <div className="footer-wordmark">Holkar</div>
            </div>
            <div className="footer-links">
              <a
                href="https://github.com/JellyFishJuggler/chatbot"
                className="footer-link"
                target="_blank"
                rel="noopener noreferrer"
              >
                GitHub
              </a>
              <a
                href="https://github.com/JellyFishJuggler"
                className="footer-link"
                target="_blank"
                rel="noopener noreferrer"
              >
                Portfolio
              </a>
            </div>
            <p className="footer-analytics">
              This site uses Google Analytics to count visits.
            </p>
          </div>
        </footer>
      </main>

      {/* Auth modal */}
      {authModalOpen && (
        <div
          className="auth-modal-backdrop"
          onClick={() => setAuthModalOpen(false)}
        >
          <div className="auth-modal" onClick={(e) => e.stopPropagation()}>
            <button
              type="button"
              className="auth-modal-close"
              onClick={() => {
                setAuthMode('login');
                setOtpUsername('');
                setAuthModalOpen(false);
              }}
              aria-label="Close"
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                close
              </span>
            </button>
            {authMode === 'otp' ? (
              <OtpScreen
                username={otpUsername}
                onBack={handleOtpBack}
                onVerified={handleOtpVerified}
              />
            ) : (
              <AuthScreen
                notice={authNotice}
                setNotice={setAuthNotice}
                onLoginSuccess={handleLoginSuccess}
                onShowOtp={(username) => {
                  setOtpUsername(username);
                  setAuthMode('otp');
                }}
              />
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function FeatureCard({ icon, title, desc }) {
  return (
    <div className="feature-card">
      <span className="material-symbols-outlined feature-icon" aria-hidden="true">
        {icon}
      </span>
      <h3 className="feature-title">{title}</h3>
      <p className="feature-desc">{desc}</p>
    </div>
  );
}

function HowStep({ number, title, desc }) {
  return (
    <li className="how-step">
      <span className="how-number">{number}</span>
      <div className="how-content">
        <strong className="how-title">{title}</strong>
        <p className="how-desc">{desc}</p>
      </div>
      <button
        type="button"
        className="how-arrow"
        aria-label="Next step"
      >
        <span className="material-symbols-outlined" aria-hidden="true">
          arrow_forward
        </span>
      </button>
    </li>
  );
}
