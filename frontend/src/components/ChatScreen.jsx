import { useEffect, useRef, useState } from 'react';
import {
  createThread as createThreadRequest,
  connectGmail,
  deleteUser,
  getSession,
  getHistory,
  getThreads,
  logout,
  sendChat as sendChatRequest,
  syncGmail,
  uploadFile,
} from '../api.js';
import { normalizeText, renderMarkdown } from '../utils/markdown.js';

let messageSequence = 0;

function newMessageId() {
  messageSequence += 1;
  return `msg-${Date.now()}-${messageSequence}`;
}

export default function ChatScreen({ username, onSessionEnd }) {
  const [threads, setThreads] = useState([]);
  const [currentThreadId, setCurrentThreadId] = useState('');
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [file, setFile] = useState(null);
  const [uploadNotice, setUploadNotice] = useState({ text: '', success: false });
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [gmailEmail, setGmailEmail] = useState('');
  const [gmailLastSync, setGmailLastSync] = useState('');
  const [gmailNotice, setGmailNotice] = useState({ text: '', error: false });
  const [connectingGmail, setConnectingGmail] = useState(false);
  const [syncingGmail, setSyncingGmail] = useState(false);

  const chatBoxRef = useRef(null);
  const inputRef = useRef(null);
  const fileInputRef = useRef(null);
  const startedRef = useRef(false);
  const historyRequestRef = useRef(0);

  useEffect(() => {
    // Guard against StrictMode's development-only double effect.
    if (startedRef.current) return;
    startedRef.current = true;

    (async () => {
      const list = await refreshThreads();
      if (!list) return;

      if (list.length === 0) {
        await createThread();
      } else {
        await openThread(list[0].thread_id);
      }
    })();
  }, []);

  useEffect(() => {
    let cancelled = false;

    getSession()
      .then(({ ok, data }) => {
        if (ok && !cancelled) {
          setGmailEmail(data.gmail_email || '');
          setGmailLastSync(data.last_gmail_sync || '');
        }
      })
      .catch(() => {});

    const params = new URLSearchParams(window.location.search);
    if (params.get('gmail') === 'connected') {
      setGmailNotice({ text: 'Gmail connected successfully.', error: false });
      params.delete('gmail');
      const query = params.toString();
      window.history.replaceState({}, '', `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`);
    }

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const chatBox = chatBoxRef.current;
    if (chatBox) {
      chatBox.scrollTop = chatBox.scrollHeight;
    }
  }, [messages]);

  useEffect(() => {
    const inputElement = inputRef.current;
    if (!inputElement) return;

    inputElement.style.height = 'auto';
    inputElement.style.height = `${Math.min(inputElement.scrollHeight, 200)}px`;
  }, [input]);

  function addMessage(message) {
    const id = newMessageId();
    setMessages((previous) => [...previous, { ...message, id }]);
    return id;
  }

  function appendError(content, retryText = null) {
    addMessage({ role: 'error', content, retryText });
  }

  async function refreshThreads() {
    try {
      const { ok, data } = await getThreads();
      if (!ok) return null;

      const list = data.thread || [];
      setThreads(list);
      return list;
    } catch (error) {
      console.error('Failed to load threads:', error);
      return null;
    }
  }

  async function openThread(threadId) {
    setCurrentThreadId(threadId);
    setMessages([]);

    const requestId = historyRequestRef.current + 1;
    historyRequestRef.current = requestId;

    try {
      const { ok, data } = await getHistory(threadId);
      if (!ok || requestId !== historyRequestRef.current) return;

      const history = data.history || [];
      setMessages(
        history.map((item) => ({
          id: newMessageId(),
          role: item.role,
          content: normalizeText(item.content),
        })),
      );
    } catch (error) {
      if (requestId === historyRequestRef.current) {
        console.error('Failed to load history:', error);
      }
    }
  }

  async function createThread() {
    try {
      const { ok, data } = await createThreadRequest();
      if (!ok || !data.thread_id) {
        appendError(
          typeof data.detail === 'string' ? data.detail : 'Could not create a new chat.',
        );
        return;
      }

      setCurrentThreadId(data.thread_id);
      setInput('');
      setMessages([]);

      const list = await refreshThreads();
      if (list) {
        await openThread(data.thread_id);
      }
    } catch {
      appendError('Failed to create a new chat.');
    }
  }

  async function sendChat(overrideMessage = null, isRetry = false) {
    const message = overrideMessage !== null ? overrideMessage : input;

    if (!message.trim() || !currentThreadId) return;

    if (!isRetry) {
      addMessage({ role: 'user', content: message });
    }
    if (overrideMessage === null) {
      setInput('');
    }

    const typingId = addMessage({ role: 'ai', content: 'Thinking...', typing: true });

    try {
      const { ok, status, data } = await sendChatRequest(message, currentThreadId);
      setMessages((previous) => previous.filter((item) => item.id !== typingId));

      if (ok) {
        addMessage({ role: 'ai', content: normalizeText(data.AIMessage) });
      } else {
        const detail = typeof data.detail === 'string' ? data.detail : '';
        const errorMessage =
          status === 401
            ? 'Unauthorized or session expired.'
            : detail || `Request failed (${status}).`;
        appendError(errorMessage, message);
      }
    } catch {
      setMessages((previous) => previous.filter((item) => item.id !== typingId));
      appendError('Failed to reach server.', message);
    }
  }

  function handleRetry(errorMessage) {
    setMessages((previous) => previous.filter((item) => item.id !== errorMessage.id));
    sendChat(errorMessage.retryText, true);
  }

  function handleKeyDown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      sendChat();
    }
  }

  function handleFileChange(event) {
    const selected = event.target.files && event.target.files[0] ? event.target.files[0] : null;
    setFile(selected);

    if (selected) {
      setUploadNotice({ text: '', success: false });
    }
  }

  function clearFile() {
    setFile(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  }

  async function handleUpload() {
    if (!file) {
      setUploadNotice({ text: 'Select a .txt or .pdf file first.', success: false });
      return;
    }

    setUploadNotice({ text: 'Uploading & indexing...', success: false });

    try {
      const { ok, data } = await uploadFile(file);
      if (ok) {
        const message = data.message || `${file.name} uploaded.`;
        clearFile();
        setUploadNotice({ text: message, success: true });
      } else {
        const detail = typeof data.detail === 'string' ? data.detail : '';
        setUploadNotice({
          text: detail || data.message || 'Upload failed.',
          success: false,
        });
      }
    } catch {
      setUploadNotice({ text: 'Server error or connection failed.', success: false });
    }
  }

  async function handleLogout() {
    try {
      const { ok, status } = await logout();
      if (!ok) {
        throw new Error(`Logout failed (${status}).`);
      }
      onSessionEnd();
    } catch {
      appendError('Could not log out. Check server connection.');
    }
  }

  async function handleConnectGmail() {
    setConnectingGmail(true);
    setGmailNotice({ text: '', error: false });
    try {
      const { ok, data } = await connectGmail();
      if (!ok || !data.auth_url) {
        setGmailNotice({ text: data.detail || data.message || 'Could not start Gmail connection.', error: true });
        setConnectingGmail(false);
        return;
      }
      window.location.assign(data.auth_url);
    } catch {
      setGmailNotice({ text: 'Could not reach the server to connect Gmail.', error: true });
      setConnectingGmail(false);
    }
  }

  async function handleSyncGmail() {
    setSyncingGmail(true);
    setGmailNotice({ text: '', error: false });
    try {
      const { ok, data } = await syncGmail();
      if (!ok) {
        setGmailNotice({
          text: data.detail || data.message || 'Gmail sync failed.',
          error: true,
        });
        return;
      }

      setGmailLastSync(data.last_gmail_sync || '');
      const count = Number(data.updated_count || 0);
      const scanned = Number(data.scanned || 0);
      const remaining = Number(data.remaining || 0);
      setGmailNotice({
        text: `Sync complete: ${count} tracker ${count === 1 ? 'update' : 'updates'} from ${scanned} ${scanned === 1 ? 'email' : 'emails'}.${remaining ? ` ${remaining} more matching emails remain; click Sync Gmail again to continue.` : ''}`,
        error: false,
      });
    } catch {
      setGmailNotice({ text: 'Could not reach the server to sync Gmail.', error: true });
    } finally {
      setSyncingGmail(false);
    }
  }

  async function handleDeleteAccount() {
    if (!username) {
      appendError('No account is signed in.');
      return;
    }
    if (
      !window.confirm(
        `Delete account @${username} and all its data? This cannot be undone.`,
      )
    ) {
      return;
    }

    try {
      const { ok, data } = await deleteUser(username);
      if (!ok) {
        appendError(
          typeof data.detail === 'string' ? data.detail : 'Could not delete the account.',
        );
        return;
      }

      await logout().catch(() => {});
      onSessionEnd({
        message: data.message || 'Account deleted.',
        success: true,
      });
    } catch {
      appendError('Failed to reach server.');
    }
  }

  return (
    <div className="container" id="chat-container">
      <aside className={`sidebar${sidebarOpen ? ' open' : ''}`} id="sidebar">
        <button
          className="new-chat-btn"
          onClick={() => {
            createThread();
            setSidebarOpen(false);
          }}
        >
          ✎ New chat
        </button>
        <div className="side-label">Chats</div>
        <div className="thread-list" id="thread-list">
          {threads.map((thread) => (
            <button
              key={thread.thread_id}
              className={`thread-chip${thread.thread_id === currentThreadId ? ' active' : ''}`}
              data-thread-id={thread.thread_id}
              title={thread.title || 'New Chat'}
              onClick={() => {
                openThread(thread.thread_id);
                setSidebarOpen(false);
              }}
            >
              {thread.title || 'New Chat'}
            </button>
          ))}
        </div>
        <div className="side-footer">
          <div className="user-badge" id="active-user-badge">
            {username ? `@${username}` : 'Signed in'}
          </div>
          <div className="gmail-status">
            {gmailEmail ? `Gmail: ${gmailEmail}` : 'Gmail not connected'}
          </div>
          {gmailLastSync && (
            <div className="gmail-last-sync">
              Last sync: {formatGmailSyncTime(gmailLastSync)}
            </div>
          )}
          <button className="gmail-connect-btn" onClick={handleConnectGmail} disabled={connectingGmail}>
            <GoogleIcon />
            {connectingGmail ? 'Connecting…' : gmailEmail ? 'Reconnect Gmail' : 'Connect Gmail'}
          </button>
          {gmailEmail && (
            <button
              className="gmail-sync-btn"
              onClick={handleSyncGmail}
              disabled={syncingGmail || connectingGmail}
            >
              {syncingGmail && <span className="gmail-sync-spinner" aria-hidden="true" />}
              {syncingGmail ? 'Syncing Gmail…' : 'Sync Gmail'}
            </button>
          )}
          {gmailNotice.text && (
            <div className={`gmail-notice${gmailNotice.error ? ' error' : ''}`} role="status">
              {gmailNotice.text}
            </div>
          )}
          <button className="logout-btn" onClick={handleLogout}>
            Log out
          </button>
          <button className="delete-btn" onClick={handleDeleteAccount}>
            Delete account
          </button>
        </div>
      </aside>

      <div
        className={`backdrop${sidebarOpen ? ' show' : ''}`}
        id="backdrop"
        onClick={() => setSidebarOpen(false)}
      />

      <main className="main">
        <div className="topbar">
          <button
            className="menu-btn"
            onClick={() => setSidebarOpen((open) => !open)}
            aria-label="Menu"
          >
            ☰
          </button>
          <span className="title">Knowledge Assistant</span>
        </div>

        <div id="chat-box" ref={chatBoxRef}>
          {messages.length === 0 && (
            <div className="empty-state" id="empty-state">
              <div className="hero">What can I help with?</div>
              Upload a <b>.txt</b> or <b>.pdf</b> using the 📎 button, then ask questions
              grounded in your files.
            </div>
          )}

          {messages.map((message, index) => (
            <MessageRow
              key={message.id}
              message={message}
              continuedAssistant={
                message.role === 'ai' && hasVisibleAssistantInCurrentTurn(messages, index)
              }
              onResend={(content) => sendChat(content, false)}
              onRetry={handleRetry}
            />
          ))}
        </div>

        <div className="chat-footer">
          {file && (
            <div className="file-chip" id="file-chip">
              <span>📄</span>
              <span id="file-name-display">{file.name}</span>
              <button className="upload-btn" onClick={handleUpload}>
                Upload
              </button>
              <button className="chip-x" onClick={clearFile} aria-label="Remove file">
                ✕
              </button>
            </div>
          )}

          <div
            id="upload-message"
            className={uploadNotice.success ? 'success' : ''}
          >
            {uploadNotice.text}
          </div>

          <div className="composer">
            <label className="attach" htmlFor="upload-file" title="Attach .txt or .pdf">
              <PaperclipIcon />
            </label>
            <input
              type="file"
              id="upload-file"
              accept=".txt,.pdf"
              className="hidden"
              ref={fileInputRef}
              onChange={handleFileChange}
            />
            <textarea
              id="chat-input"
              ref={inputRef}
              rows={1}
              placeholder="Ask anything about your documents..."
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={handleKeyDown}
            />
            <button className="send-btn" onClick={() => sendChat()} aria-label="Send">
              <SendIcon />
            </button>
          </div>

          <div className="disclaimer">
            Answers are generated from your uploaded documents. Shift + Enter for a new
            line.
          </div>
        </div>
      </main>
    </div>
  );
}

function formatGmailSyncTime(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

function hasVisibleAssistantInCurrentTurn(messages, index) {
  for (let cursor = index - 1; cursor >= 0; cursor -= 1) {
    const previous = messages[cursor];
    if (previous.role === 'user' || previous.role === 'error') return false;
    if (previous.role === 'ai' && (previous.typing || normalizeText(previous.content).trim())) {
      return true;
    }
  }
  return false;
}

function MessageRow({ message, continuedAssistant, onResend, onRetry }) {
  if (message.role === 'user') {
    return (
      <div className="msg-row user">
        <div className="chat-msg user">{message.content}</div>
        <button
          type="button"
          className="resend-btn"
          onClick={() => onResend(message.content)}
        >
          ↻ Resend
        </button>
      </div>
    );
  }

  if (message.role === 'ai') {
    if (!message.typing && !normalizeText(message.content).trim()) return null;

    if (message.typing) {
      return <div className={`chat-msg ai typing${continuedAssistant ? ' continuation' : ''}`}>{message.content}</div>;
    }

    return (
      <div
        className={`chat-msg ai${continuedAssistant ? ' continuation' : ''}`}
        dangerouslySetInnerHTML={{ __html: renderMarkdown(message.content) }}
      />
    );
  }

  return (
    <div className="chat-msg error">
      {message.content}
      {message.retryText && (
        <button type="button" className="retry-btn" onClick={() => onRetry(message)}>
          ↻ Retry
        </button>
      )}
    </div>
  );
}

function GoogleIcon() {
  return (
    <svg className="google-icon" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <path fill="#4285F4" d="M43.6 24.5c0-1.4-.1-2.8-.4-4.1H24v7.8h11a9.4 9.4 0 0 1-4.1 6.2v5.1h6.6c3.9-3.6 6.1-8.8 6.1-15Z" />
      <path fill="#34A853" d="M24 44c5.5 0 10.1-1.8 13.5-4.9l-6.6-5.1c-1.8 1.2-4 1.9-6.9 1.9-5.3 0-9.8-3.6-11.4-8.4H5.8v5.3A20 20 0 0 0 24 44Z" />
      <path fill="#FBBC05" d="M12.6 27.5a12 12 0 0 1 0-7v-5.3H5.8a20 20 0 0 0 0 17.6l6.8-5.3Z" />
      <path fill="#EA4335" d="M24 12.1c3 0 5.7 1 7.8 3.1l5.9-5.9A19.7 19.7 0 0 0 24 4 20 20 0 0 0 5.8 15.2l6.8 5.3c1.6-4.8 6.1-8.4 11.4-8.4Z" />
    </svg>
  );
}

function PaperclipIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="m21.4 11.1-8.9 8.9a6 6 0 0 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5" />
    </svg>
  );
}

function SendIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="M12 19V5m-7 7 7-7 7 7" />
    </svg>
  );
}
