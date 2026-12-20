/* Guest demo window — self-contained, no auth, no network.
 * Swappable for a real guest sandbox later.
 */
import { useState, useRef, useEffect, useCallback } from 'react';
import { trackEvent } from '../../utils/analytics.js';
import {
  DEMO_APPLICATIONS,
  DEMO_LIBRARY,
  DEMO_CHAT_REPLIES,
  DEMO_CHAT_CHIPS,
  DEMO_FALLBACK_REPLY,
  DEMO_STATUSES,
} from './demoData.js';

const STATUS_TINTS = {
  Applied: { bg: '#E8EEFF', text: '#2A44C9', border: '#B7C4FF' },
  Assessment: { bg: '#FFF1D6', text: '#8A5A00', border: '#EADB9A' },
  Interview: { bg: '#DDF6E6', text: '#176B3A', border: '#B9E2C7' },
  Rejected: { bg: '#FFE3E3', text: '#A12B2B', border: '#F2B8B8' },
  Ghosted: { bg: '#ECEDF2', text: '#4A4E5E', border: '#D5D6DE' },
  Withdrawn: { bg: '#ECEDF2', text: '#4A4E5E', border: '#D5D6DE' },
};

/* ---------- Chart (SVG bar chart) ---------- */
function StatusChart() {
  const counts = {};
  DEMO_STATUSES.forEach((s) => (counts[s] = 0));
  DEMO_APPLICATIONS.forEach((a) => {
    if (a.status) counts[a.status] = (counts[a.status] || 0) + 1;
  });
  const max = Math.max(...Object.values(counts), 1);

  return (
    <div className="demo-chart-card">
      <div className="demo-chart-title">Applications by status</div>
      <svg
        width="100%"
        height="140"
        role="img"
        aria-label="Applications by status"
      >
        {DEMO_STATUSES.map((status, i) => {
          const count = counts[status] || 0;
          const barHeight = (count / max) * 90;
          const y = 120 - barHeight;
          const tint = STATUS_TINTS[status] || STATUS_TINTS.Applied;
          const cx = 40 + i * 70;
          return (
            <g key={status}>
              <rect
                x={cx - 22}
                y={y}
                width={44}
                height={Math.max(barHeight, 2)}
                fill={tint.bg}
                stroke={tint.border}
                strokeWidth={1}
                rx={3}
              />
              <rect
                x={cx - 16}
                y={y + Math.max(barHeight - 4, 0)}
                width={32}
                height={Math.max(barHeight - 4, 2)}
                fill={tint.text}
                rx={2}
              />
              <text
                x={cx}
                y={132}
                textAnchor="middle"
                fontSize="10"
                fill="var(--text-muted)"
              >
                {count}
              </text>
              <text
                x={cx}
                y={y > 10 ? y - 6 : 108}
                textAnchor="middle"
                fontSize="9"
                fill="var(--text-muted)"
              >
                {status}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

/* ---------- Chat tab ---------- */
function ChatTab() {
  const [messages, setMessages] = useState([
    {
      id: 'msg-0',
      role: 'assistant',
      content:
        'Welcome to the ApplyIQ demo! Click a suggestion chip or type your own question.',
    },
  ]);
  const [input, setInput] = useState('');
  const [typing, setTyping] = useState(false);
  const scrollRef = useRef(null);

  const scrollToBottom = useCallback(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, []);

  useEffect(() => {
    scrollToBottom();
  }, [messages, typing, scrollToBottom]);

  const addUserMessage = (content) => {
    const id = `msg-${Date.now()}`;
    setMessages((prev) => [...prev, { id, role: 'user', content }]);
  };

  const addAssistantMessage = (content, withChart = false) => {
    const id = `msg-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      { id, role: 'assistant', content, withChart },
    ]);
  };

  const handleChipClick = (chipText) => {
    addUserMessage(chipText);
    trackEvent('demo_chat_chip_click', { chip: chipText });
    setTyping(true);
    const key = chipText.toLowerCase().replace(/[?\.]/g, '').trim();
    setTimeout(() => {
      setTyping(false);
      const entry = DEMO_CHAT_REPLIES[key];
      if (entry) {
        addAssistantMessage(entry.text, entry.chart === true);
      } else {
        addAssistantMessage(DEMO_FALLBACK_REPLY);
      }
    }, 800);
  };

  const handleSubmit = (event) => {
    event.preventDefault();
    const text = input.trim();
    if (!text) return;
    addUserMessage(text);
    setInput('');
    setTyping(true);
    setTimeout(() => {
      setTyping(false);
      addAssistantMessage(DEMO_FALLBACK_REPLY);
    }, 800);
  };

  return (
    <div className="demo-chat-wrap">
      <div className="demo-chat-header">
        <p className="demo-chat-prompt">
          Try a suggestion chip or type below:
        </p>
        <div className="demo-chips">
          {DEMO_CHAT_CHIPS.map((chip) => (
            <button
              key={chip.text}
              type="button"
              className="demo-chip"
              onClick={() => handleChipClick(chip.text)}
              aria-label={chip.text}
            >
              <span
                className="material-symbols-outlined demo-chip-icon"
                aria-hidden="true"
              >
                {chip.icon}
              </span>
              {chip.text}
            </button>
          ))}
        </div>
      </div>

      <div ref={scrollRef} className="demo-chat-scroll">
        {messages.map((message, index) => {
          const isUser = message.role === 'user';
          return (
            <div
              key={message.id}
              className={`demo-message-row ${isUser ? 'user' : 'assistant'}`}
            >
              {isUser ? (
                <div className="demo-message-bubble user">
                  {message.content}
                </div>
              ) : (
                <>
                  <div className="demo-message-bubble assistant">
                    {message.content}
                  </div>
                  {message.withChart && <StatusChart />}
                </>
              )}
              {typing &&
                index === messages.length - 1 && (
                  <div className="demo-typing">
                    <div className="demo-typing-bubble">
                      typing{'.'.repeat(((Date.now() / 400) % 3) | 0 + 1)}
                    </div>
                  </div>
                )}
            </div>
          );
        })}
      </div>

      <form className="demo-composer-form" onSubmit={handleSubmit}>
        <button
          type="button"
          className="demo-attach-btn"
          title="Attach a file"
          onClick={() => {}}
          aria-label="Attach file"
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            attach_file
          </span>
        </button>
        <input
          type="text"
          className="demo-composer-input"
          value={input}
          onChange={(event) => setInput(event.target.value)}
          placeholder="Type a message…"
          disabled={typing}
        />
        <button
          type="submit"
          className="demo-send-btn"
          disabled={!input.trim() || typing}
          aria-label="Send"
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            arrow_upward
          </span>
        </button>
      </form>
    </div>
  );
}

/* ---------- Applications tab ---------- */
function ApplicationsTab() {
  const [applications, setApplications] = useState(
    DEMO_APPLICATIONS.map((a) => ({ ...a }))
  );
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');

  const q = search.trim().toLowerCase();
  const filtered = applications.filter((a) => {
    if (
      q &&
      !`${a.company} ${a.role} ${a.notes}`
        .toLowerCase()
        .includes(q)
    )
      return false;
    if (statusFilter && a.status !== statusFilter) return false;
    return true;
  });

  const handleStatusChange = (id, status) => {
    setApplications((prev) =>
      prev.map((a) => (a.id === id ? { ...a, status } : a))
    );
  };

  return (
    <div className="demo-apps-wrap">
      <div className="demo-apps-toolbar">
        <input
          type="search"
          className="demo-apps-search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search company, role, notes…"
        />
        <select
          className="demo-apps-filter"
          value={statusFilter}
          onChange={(event) => setStatusFilter(event.target.value)}
        >
          <option value="">All statuses</option>
          {DEMO_STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
      </div>

      <div className="demo-apps-table-wrap">
        <table className="demo-apps-table">
          <thead>
            <tr>
              <th>Company</th>
              <th>Role</th>
              <th>Track</th>
              <th>Status</th>
              <th>Source</th>
              <th>Date</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((app) => (
              <tr key={app.id}>
                <td>{app.company}</td>
                <td>{app.role}</td>
                <td>{app.track}</td>
                <td>
                  <select
                    value={app.status}
                    onChange={(event) =>
                      handleStatusChange(app.id, event.target.value)
                    }
                    className="demo-app-status-select"
                  >
                    {DEMO_STATUSES.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                </td>
                <td>{app.source}</td>
                <td>{app.date}</td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={6}>No applications match these filters.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <div className="demo-apps-count">
        {filtered.length} of {applications.length} applications
      </div>
    </div>
  );
}

/* ---------- Library tab ---------- */
function LibraryTab() {
  return (
    <div className="demo-library-wrap">
      {DEMO_LIBRARY.map((doc) => (
        <div key={doc.name} className="demo-library-doc">
          <span className="demo-library-doc-icon">
            <span className="material-symbols-outlined" aria-hidden="true">
              description
            </span>
          </span>
          <div>
            <div className="demo-library-doc-name">{doc.name}</div>
            <div className="demo-library-doc-meta">
              {doc.chunks} chunks • Sample document
            </div>
          </div>
        </div>
      ))}
      <div className="demo-library-dropzone">
        <span
          className="material-symbols-outlined demo-library-dropzone-icon"
          aria-hidden="true"
        >
          upload_file
        </span>
        <div className="demo-library-dropzone-title">
          Upload your own after signing up
        </div>
        <div style={{ fontSize: 12 }}>Dropzone disabled in demo mode</div>
      </div>
    </div>
  );
}

/* ---------- Main DemoWindow ---------- */
export default function DemoWindow({ onSignup }) {
  const [activeTab, setActiveTab] = useState('chat');
  const [resetKey, setResetKey] = useState(0);

  const handleReset = () => {
    setResetKey((k) => k + 1);
    setActiveTab('chat');
  };

  const tabConfigs = [
    { key: 'chat', label: 'Chat', icon: 'chat_bubble' },
    { key: 'applications', label: 'Applications', icon: 'table_rows' },
    { key: 'library', label: 'Library', icon: 'folder_open' },
  ];

  return (
    <div className="demo-window">
      {/* Title bar */}
      <div className="demo-title-bar">
        <div className="demo-traffic-lights">
          <span className="demo-light red" aria-hidden="true" />
          <span className="demo-light yellow" aria-hidden="true" />
          <span className="demo-light green" aria-hidden="true" />
        </div>
        <div className="demo-title-group">
          <span className="demo-window-title">ApplyIQ</span>
          <span className="demo-badge">Sample data</span>
        </div>
        <div>
          <button
            type="button"
            className="demo-reset-btn"
            onClick={handleReset}
          >
            Reset demo
          </button>
        </div>
      </div>

      {/* Body: sidebar tabs + content */}
      <div className="demo-body">
        <div className="demo-sidebar">
          {tabConfigs.map(({ key, label, icon }) => {
            const isActive = activeTab === key;
            return (
              <button
                key={key}
                type="button"
                className={`demo-tab${isActive ? ' active' : ''}`}
                onClick={() => {
                  trackEvent('demo_tab_switch', { tab: key });
                  setActiveTab(key);
                }}
              >
                <span
                  className="material-symbols-outlined demo-tab-icon"
                  aria-hidden="true"
                >
                  {icon}
                </span>
                {label}
              </button>
            );
          })}
        </div>

        <div className="demo-content">
          {activeTab === 'chat' && <ChatTab key={resetKey} />}
          {activeTab === 'applications' && (
            <ApplicationsTab key={resetKey} />
          )}
          {activeTab === 'library' && <LibraryTab key={resetKey} />}
        </div>
      </div>

      {/* Footer strip */}
      <div className="demo-footer">
        <span className="demo-footer-text">
          Sample data — sign up to track your real applications
        </span>
        <button
          type="button"
          className="demo-footer-signup"
          onClick={() => {
            trackEvent('demo_signup_click');
            onSignup();
          }}
        >
          Sign up
        </button>
      </div>
    </div>
  );
}
