import { useEffect, useRef, useState } from 'react';
import {
  createThread as createThreadRequest,
  connectGmail,
  deleteUser,
  deleteLibraryFile,
  deleteThread as deleteThreadRequest,
  deleteApplication,
  getApplications,
  getLibrary,
  getSession,
  getHistory,
  getThreads,
  getChartImageUrl,
  logout,
  sendChatStream as sendChatStreamRequest,
  syncGmail,
  updateApplication,
  uploadLibraryFile,
} from '../api.js';
import { normalizeText, renderMarkdown } from '../utils/markdown.js';

let messageSequence = 0;

const APPLICATION_STATUSES = [
  'Applied',
  'Viewed',
  'Replied',
  'Assessment',
  'Interview',
  'Offer',
  'Rejected',
  'Ghosted',
  'Withdrawn',
  'To Be Sent',
  'In Progress',
];
const APPLICATIONS_PER_PAGE = 20;

function newMessageId() {
  messageSequence += 1;
  return `msg-${Date.now()}-${messageSequence}`;
}

function applicationStatusClass(status) {
  const slug = String(status || 'unknown')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
  return `status-${slug}`;
}

export default function ChatScreen({ username, onSessionEnd }) {
  const [threads, setThreads] = useState([]);
  const [currentThreadId, setCurrentThreadId] = useState('');
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [file, setFile] = useState(null);
  const [uploadNotice, setUploadNotice] = useState({ text: '', success: false });
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [threadMenuId, setThreadMenuId] = useState('');
  const [gmailEmail, setGmailEmail] = useState('');
  const [gmailLastSync, setGmailLastSync] = useState('');
  const [gmailNotice, setGmailNotice] = useState({ text: '', error: false });
  const [accountNotice, setAccountNotice] = useState({ text: '', error: false });
  const [connectingGmail, setConnectingGmail] = useState(false);
  const [syncingGmail, setSyncingGmail] = useState(false);
  const [activeView, setActiveView] = useState('chat');
  const [profileSection, setProfileSection] = useState('account');
  const [libraryItems, setLibraryItems] = useState([]);
  const [libraryLoading, setLibraryLoading] = useState(false);
  const [libraryUploading, setLibraryUploading] = useState(false);
  const [libraryNotice, setLibraryNotice] = useState({ text: '', error: false });
  const [selectedLibraryFile, setSelectedLibraryFile] = useState('');
  const [deletingLibraryFile, setDeletingLibraryFile] = useState('');
  const [applications, setApplications] = useState([]);
  const [applicationsLoading, setApplicationsLoading] = useState(false);
  const [applicationsNotice, setApplicationsNotice] = useState({ text: '', error: false });
  const [savingApplicationId, setSavingApplicationId] = useState(null);
  const [deletingApplicationId, setDeletingApplicationId] = useState(null);
  const [applicationsPage, setApplicationsPage] = useState(1);
  const [expandedApplicationId, setExpandedApplicationId] = useState(null);
  const [applicationsSearch, setApplicationsSearch] = useState('');
  const [applicationsStatusFilter, setApplicationsStatusFilter] = useState('');
  const [applicationsTrackFilter, setApplicationsTrackFilter] = useState('');
  const [applicationsSourceFilter, setApplicationsSourceFilter] = useState('');

  const chatBoxRef = useRef(null);
  const inputRef = useRef(null);
  const fileInputRef = useRef(null);
  const libraryFileInputRef = useRef(null);
  const startedRef = useRef(false);
  const historyRequestRef = useRef(0);

  function scrollChatToBottom() {
    requestAnimationFrame(() => {
      const chatBox = chatBoxRef.current;
      if (chatBox) {
        chatBox.scrollTop = chatBox.scrollHeight;
      }
    });
  }

  const applicationStatusOptions = [
    ...APPLICATION_STATUSES.filter((status) =>
      applications.some((application) => application.status === status),
    ),
    ...Array.from(
      new Set(
        applications
          .map((application) => application.status)
          .filter((status) => status && !APPLICATION_STATUSES.includes(status)),
      ),
    ),
  ];
  const applicationTrackOptions = Array.from(
    new Set(applications.map((application) => application.role_track || 'Other')),
  ).sort();
  const applicationSourceOptions = Array.from(
    new Set(applications.map((application) => application.source || 'Other')),
  ).sort();

  const applicationsQuery = applicationsSearch.trim().toLowerCase();
  const filteredApplications = applications.filter((application) => {
    if (applicationsQuery) {
      const searchable = `${application.company || ''} ${application.role || ''} ${application.notes || ''}`.toLowerCase();
      if (!searchable.includes(applicationsQuery)) return false;
    }
    if (applicationsStatusFilter && application.status !== applicationsStatusFilter) {
      return false;
    }
    if (
      applicationsTrackFilter &&
      (application.role_track || 'Other') !== applicationsTrackFilter
    ) {
      return false;
    }
    if (
      applicationsSourceFilter &&
      (application.source || 'Other') !== applicationsSourceFilter
    ) {
      return false;
    }
    return true;
  });

  const applicationsPageCount = Math.max(
    1,
    Math.ceil(filteredApplications.length / APPLICATIONS_PER_PAGE),
  );
  const currentApplicationsPage = Math.min(applicationsPage, applicationsPageCount);
  const pagedApplications = filteredApplications.slice(
    (currentApplicationsPage - 1) * APPLICATIONS_PER_PAGE,
    currentApplicationsPage * APPLICATIONS_PER_PAGE,
  );

  useEffect(() => {
    setApplicationsPage(1);
  }, [
    applicationsSearch,
    applicationsStatusFilter,
    applicationsTrackFilter,
    applicationsSourceFilter,
  ]);

  useEffect(() => {
    setApplicationsPage((page) =>
      Math.min(
        page,
        Math.max(1, Math.ceil(filteredApplications.length / APPLICATIONS_PER_PAGE)),
      ),
    );
  }, [filteredApplications.length]);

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
      setActiveView('profile');
      setProfileSection('account');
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
    if (!threadMenuId) return;

    const closeMenu = () => setThreadMenuId('');
    document.addEventListener('mousedown', closeMenu);
    return () => document.removeEventListener('mousedown', closeMenu);
  }, [threadMenuId]);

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

  function appendError(content, retryText = null, retryFile = null, errorDetails = {}) {
    addMessage({
      role: 'error',
      content,
      retryText,
      retryFile,
      errorCode: errorDetails.errorCode || '',
      errorId: errorDetails.errorId || '',
    });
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

  async function loadLibrary({ clearNotice = true } = {}) {
    setLibraryLoading(true);
    if (clearNotice) setLibraryNotice({ text: '', error: false });
    try {
      const { ok, data } = await getLibrary();
      if (!ok) {
        setLibraryNotice({
          text: typeof data.detail === 'string' ? data.detail : 'Could not load library.',
          error: true,
        });
        return;
      }

      const rows = Array.isArray(data) ? data : [];
      const grouped = new Map();
      for (const row of rows) {
        const name = row.filename || 'Untitled';
        const existing = grouped.get(name);
        if (existing) {
          existing.chunks += 1;
        } else {
          grouped.set(name, { filename: name, chunks: 1 });
        }
      }
      const items = Array.from(grouped.values()).sort((a, b) =>
        a.filename.localeCompare(b.filename),
      );
      setLibraryItems(items);
      setSelectedLibraryFile((current) =>
        current && items.some((item) => item.filename === current) ? current : '',
      );
    } catch {
      setLibraryNotice({ text: 'Failed to reach server.', error: true });
    } finally {
      setLibraryLoading(false);
    }
  }

  async function handleLibraryFileChange(event) {
    const selectedFile = event.target.files?.[0];
    event.target.value = '';
    if (!selectedFile) return;

    setLibraryUploading(true);
    setLibraryNotice({ text: '', error: false });
    try {
      const { ok, data } = await uploadLibraryFile(selectedFile);
      if (!ok) {
        setLibraryNotice({
          text: typeof data.detail === 'string' ? data.detail : 'Could not upload file.',
          error: true,
        });
        return;
      }

      setLibraryNotice({
        text: data.message || `${selectedFile.name} uploaded successfully.`,
        error: false,
      });
      await loadLibrary({ clearNotice: false });
    } catch {
      setLibraryNotice({ text: 'Failed to reach server.', error: true });
    } finally {
      setLibraryUploading(false);
    }
  }

  async function handleDeleteLibraryFile() {
    if (!selectedLibraryFile) {
      setLibraryNotice({ text: 'Select a file to delete.', error: true });
      return;
    }
    if (!window.confirm(`Delete "${selectedLibraryFile}" from your library?`)) return;

    setDeletingLibraryFile(selectedLibraryFile);
    setLibraryNotice({ text: '', error: false });
    try {
      const { ok, data } = await deleteLibraryFile(selectedLibraryFile);
      if (!ok) {
        setLibraryNotice({
          text: typeof data.detail === 'string' ? data.detail : 'Could not delete file.',
          error: true,
        });
        return;
      }
      setLibraryNotice({
        text: data.message || `"${selectedLibraryFile}" deleted.`,
        error: false,
      });
      setSelectedLibraryFile('');
      await loadLibrary();
    } catch {
      setLibraryNotice({ text: 'Failed to reach server.', error: true });
    } finally {
      setDeletingLibraryFile('');
    }
  }

  function openLibrary() {
    setActiveView('profile');
    setProfileSection('library');
    setSidebarOpen(false);
    loadLibrary();
  }

  async function loadApplications({ clearNotice = true } = {}) {
    setApplicationsLoading(true);
    if (clearNotice) setApplicationsNotice({ text: '', error: false });
    try {
      const { ok, data } = await getApplications();
      if (!ok) {
        setApplicationsNotice({
          text: typeof data.detail === 'string' ? data.detail : 'Could not load applications.',
          error: true,
        });
        return;
      }

      setApplications(Array.isArray(data.entries) ? data.entries : []);
    } catch {
      setApplicationsNotice({ text: 'Failed to reach server.', error: true });
    } finally {
      setApplicationsLoading(false);
    }
  }

  function openApplications() {
    setActiveView('profile');
    setProfileSection('applications');
    setSidebarOpen(false);
    loadApplications();
  }

  function exportApplicationsCsv() {
    const header = [
      'Company',
      'Role',
      'Track',
      'Status',
      'Source',
      'Applied Date',
      'Notes',
      'Job Link',
    ];
    const rows = filteredApplications.map((application) => [
      application.company || '',
      application.role || '',
      application.role_track || '',
      application.status || '',
      application.source || '',
      application.date_applied || '',
      application.notes || '',
      application.job_url || '',
    ]);
    const escapeCsv = (value) => `"${String(value).replace(/"/g, '""')}"`;
    const csv = [header, ...rows]
      .map((row) => row.map(escapeCsv).join(','))
      .join('\r\n');
    const blob = new Blob([`\ufeff${csv}`], { type: 'text/csv;charset=utf-8;' });
    const downloadUrl = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = downloadUrl;
    link.download = `applications-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(downloadUrl);
  }

  async function handleApplicationStatusChange(application, status) {
    if (status === application.status) return;

    setSavingApplicationId(application.id);
    setApplicationsNotice({ text: '', error: false });
    try {
      const { ok, data } = await updateApplication(application.id, { status });
      if (!ok) {
        setApplicationsNotice({
          text: typeof data.detail === 'string' ? data.detail : 'Could not update application.',
          error: true,
        });
        return;
      }

      setApplications((previous) =>
        previous.map((item) =>
          item.id === application.id ? { ...item, ...data.entry } : item,
        ),
      );
      setApplicationsNotice({
        text: `Updated ${application.company || 'application'} to ${status}.`,
        error: false,
      });
    } catch {
      setApplicationsNotice({ text: 'Failed to reach server.', error: true });
    } finally {
      setSavingApplicationId(null);
    }
  }

  async function handleDeleteApplication(application) {
    if (!window.confirm(`Delete ${application.company || 'this application'} — ${application.role || 'role'}?`)) {
      return;
    }

    setDeletingApplicationId(application.id);
    setApplicationsNotice({ text: '', error: false });
    try {
      const { ok, data } = await deleteApplication(application.id);
      if (!ok) {
        setApplicationsNotice({
          text: typeof data.detail === 'string' ? data.detail : 'Could not delete application.',
          error: true,
        });
        return;
      }

      setApplications((previous) => previous.filter((item) => item.id !== application.id));
      setApplicationsNotice({ text: 'Application deleted.', error: false });
    } catch {
      setApplicationsNotice({ text: 'Failed to reach server.', error: true });
    } finally {
      setDeletingApplicationId(null);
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
        history.map((item) => {
          const role = item.role === 'assistant' ? 'ai' : item.role;
          const assistantMessage = isAssistantRole(role)
            ? normalizeAssistantMessage(
                item.content,
                item.chart_urls || item.chart_url || item.chartUrl,
              )
            : { content: normalizeText(item.content), chartUrls: [] };
          return {
            id: newMessageId(),
            role,
            ...assistantMessage,
            sources: isAssistantRole(role) && Array.isArray(item.sources) ? item.sources : [],
            attachmentName: item.attachmentName || '',
          };
        }),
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

  async function handleDeleteThread(threadId) {
    setThreadMenuId('');

    const thread = threads.find((item) => item.thread_id === threadId);
    const label = thread && thread.title ? `"${thread.title}"` : 'this chat';
    if (!window.confirm(`Delete ${label}? This cannot be undone.`)) return;

    try {
      const { ok, data } = await deleteThreadRequest(threadId);
      if (!ok) {
        appendError(
          typeof data.detail === 'string' ? data.detail : 'Could not delete the chat.',
        );
        return;
      }

      const list = await refreshThreads();
      if (!list) return;

      if (threadId === currentThreadId) {
        if (list.length > 0) {
          await openThread(list[0].thread_id);
        } else {
          await createThread();
        }
      }
    } catch {
      appendError('Failed to reach server.');
    }
  }

  async function sendChat(overrideMessage = null, isRetry = false, attachedFile = null) {
    const message = overrideMessage !== null ? overrideMessage : input;
    const fileToSend = attachedFile || file;

    if ((!message.trim() && !fileToSend) || !currentThreadId) return;

    if (!isRetry) {
      const hasText = Boolean(message.trim());
      addMessage({
        role: 'user',
        content: hasText ? message : `📎 ${fileToSend.name}`,
        attachmentName: hasText && fileToSend ? fileToSend.name : '',
      });
    }
    if (overrideMessage === null) {
      setInput('');
      clearFile();
    }
    setUploadNotice({ text: '', success: false });

    const typingId = addMessage({
      role: 'ai',
      content: 'Thinking...',
      typing: true,
      isSearching: false,
      searchQuery: '',
    });
    let responseData = null;
    let collectedSources = [];
    const collectedCharts = [];

    try {
      await sendChatStreamRequest(message, currentThreadId, fileToSend, (event) => {
        if (event.type === 'tool_start') {
          setMessages((previous) =>
            previous.map((item) =>
              item.id === typingId
                ? { ...item, isSearching: true, searchQuery: event.query || '' }
                : item,
            ),
          );
        } else if (event.type === 'tool_end') {
          const knownUrls = new Set(collectedSources.map((source) => source.url));
          for (const source of Array.isArray(event.sources) ? event.sources : []) {
            if (
              source &&
              typeof source.url === 'string' &&
              !knownUrls.has(source.url)
            ) {
              knownUrls.add(source.url);
              collectedSources.push(source);
            }
          }
          setMessages((previous) =>
            previous.map((item) =>
              item.id === typingId ? { ...item, isSearching: false } : item,
            ),
          );
        } else if (event.type === 'chart') {
          if (typeof event.url === 'string' && !collectedCharts.includes(event.url)) {
            collectedCharts.push(event.url);
          }
        } else if (event.type === 'complete') {
          responseData = event;
        }
      });

      setMessages((previous) => previous.filter((item) => item.id !== typingId));
      if (!responseData) {
        throw new Error('The server closed the response before it was complete.');
      }
      addMessage({
        role: 'ai',
        ...normalizeAssistantMessage(
          responseData.AIMessage,
          [
            ...new Set([
              ...(Array.isArray(responseData.chart_urls) ? responseData.chart_urls : []),
              ...collectedCharts,
            ]),
          ],
        ),
        sources: Array.isArray(responseData.sources) ? responseData.sources : collectedSources,
      });
    } catch (error) {
      setMessages((previous) => previous.filter((item) => item.id !== typingId));
      appendError(
        error instanceof TypeError
          ? 'Failed to reach server.'
          : error.errorCode
            ? error.message
            : 'Something went wrong while generating the response. Please retry.',
        message,
        fileToSend,
        error,
      );
    }
  }

  function handleRetry(errorMessage) {
    setMessages((previous) => previous.filter((item) => item.id !== errorMessage.id));
    sendChat(errorMessage.retryText, true, errorMessage.retryFile || null);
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

  async function handleLogout() {
    setAccountNotice({ text: '', error: false });
    try {
      const { ok, status } = await logout();
      if (!ok) {
        throw new Error(`Logout failed (${status}).`);
      }
      onSessionEnd();
    } catch {
      setAccountNotice({ text: 'Could not log out. Check server connection.', error: true });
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
      setAccountNotice({ text: 'No account is signed in.', error: true });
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
        setAccountNotice({
          text: typeof data.detail === 'string' ? data.detail : 'Could not delete the account.',
          error: true,
        });
        return;
      }

      await logout().catch(() => {});
      onSessionEnd({
        message: data.message || 'Account deleted.',
        success: true,
      });
    } catch {
      setAccountNotice({ text: 'Failed to reach server.', error: true });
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
            <div key={thread.thread_id} className="thread-item">
              <div className="thread-row">
                <button
                  className={`thread-chip${thread.thread_id === currentThreadId ? ' active' : ''}`}
                  data-thread-id={thread.thread_id}
                  title={thread.title || 'New Chat'}
                  onClick={() => {
                    openThread(thread.thread_id);
                    setSidebarOpen(false);
                    setThreadMenuId('');
                  }}
                >
                  {thread.title || 'New Chat'}
                </button>
                <button
                  type="button"
                  className={`thread-menu-btn${threadMenuId === thread.thread_id ? ' active' : ''}`}
                  aria-label={`Options for ${thread.title || 'New Chat'}`}
                  aria-expanded={threadMenuId === thread.thread_id}
                  onMouseDown={(event) => event.stopPropagation()}
                  onClick={() =>
                    setThreadMenuId((open) =>
                      open === thread.thread_id ? '' : thread.thread_id,
                    )
                  }
                >
                  ⋯
                </button>
              </div>
              {threadMenuId === thread.thread_id && (
                <div className="thread-menu" onMouseDown={(event) => event.stopPropagation()}>
                  <button
                    type="button"
                    className="thread-menu-delete"
                    onClick={() => handleDeleteThread(thread.thread_id)}
                  >
                    <span className="material-symbols-outlined" aria-hidden="true">
                      delete
                    </span>
                    Delete
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
        <div className="side-footer">
          <button
            className="profile-link"
            onClick={() => {
              setActiveView('profile');
              setProfileSection('account');
              setSidebarOpen(false);
            }}
          >
            <span className="profile-avatar" aria-hidden="true">
              {(username || '?').slice(0, 1).toUpperCase()}
            </span>
            <span className="profile-link-name">
              <strong>{username ? `@${username}` : 'Signed in'}</strong>
              <span>Profile & settings</span>
            </span>
          </button>
          {gmailEmail ? (
            <button
              className="btn btn-gmail gmail-sync-btn"
              onClick={handleSyncGmail}
              disabled={syncingGmail || connectingGmail}
            >
              {syncingGmail && <span className="gmail-sync-spinner" aria-hidden="true" />}
              {syncingGmail ? 'Syncing Gmail…' : 'Sync Gmail'}
            </button>
          ) : (
            <button
              className="btn btn-gmail gmail-connect-btn"
              onClick={handleConnectGmail}
              disabled={connectingGmail}
            >
              <GoogleIcon />
              {connectingGmail ? 'Connecting…' : 'Connect Gmail'}
            </button>
          )}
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
          <span className="title">ApplyIQ</span>
          <div className="top-tabs" aria-label="View">
            <button
              className={`top-tab${activeView === 'chat' ? ' active' : ''}`}
              onClick={() => setActiveView('chat')}
            >
              Chat
            </button>
            <button
              className={`top-tab${activeView === 'profile' ? ' active' : ''}`}
              onClick={() => {
                setActiveView('profile');
                setProfileSection('account');
              }}
            >
              Profile
            </button>
          </div>
        </div>

        {activeView === 'profile' && (
          <div className="profile-view">
            <header className="profile-header">
              <div>
                <h1 className="profile-title serif-accent">Your <em>profile</em></h1>
                <p className="profile-subtitle">Manage your account, connected Gmail, and workspace data.</p>
              </div>
              <nav className="profile-tabs" aria-label="Profile sections">
                <button
                  className={`profile-tab${profileSection === 'account' ? ' active' : ''}`}
                  onClick={() => setProfileSection('account')}
                >
                  Account
                </button>
                <button
                  className={`profile-tab${profileSection === 'library' ? ' active' : ''}`}
                  onClick={openLibrary}
                >
                  Library
                </button>
                <button
                  className={`profile-tab${profileSection === 'applications' ? ' active' : ''}`}
                  onClick={openApplications}
                >
                  Applications
                </button>
              </nav>
            </header>
            {profileSection === 'account' && (
              <section className="profile-account">
                <div className="profile-account-card">
                  <div className="profile-card-heading">
                    <h2>Account</h2>
                    <p>Signed in as @{username}</p>
                  </div>
                  <div className="profile-setting">
                    <div className="profile-setting-copy">
                      <strong>Google account</strong>
                      <span className="gmail-status">
                        {gmailEmail ? `Connected as ${gmailEmail}` : 'Gmail is not connected'}
                      </span>
                      {gmailLastSync && (
                        <span className="gmail-last-sync">
                          Last sync: {formatGmailSyncTime(gmailLastSync)}
                        </span>
                      )}
                    </div>
                    <div className="profile-setting-actions">
                      <button
                        className="btn btn-gmail gmail-connect-btn"
                        onClick={handleConnectGmail}
                        disabled={connectingGmail}
                      >
                        <GoogleIcon />
                        {connectingGmail ? 'Connecting…' : gmailEmail ? 'Reconnect Gmail' : 'Connect Gmail'}
                      </button>
                      {gmailEmail && (
                        <button
                          className="btn btn-gmail gmail-sync-btn"
                          onClick={handleSyncGmail}
                          disabled={syncingGmail || connectingGmail}
                        >
                          {syncingGmail && <span className="gmail-sync-spinner" aria-hidden="true" />}
                          {syncingGmail ? 'Syncing Gmail…' : 'Sync Gmail'}
                        </button>
                      )}
                    </div>
                  </div>
                  {gmailNotice.text && (
                    <div className={`gmail-notice${gmailNotice.error ? ' error' : ''}`} role="status">
                      {gmailNotice.text}
                    </div>
                  )}
                  {accountNotice.text && (
                    <div className={`gmail-notice${accountNotice.error ? ' error' : ''}`} role="status">
                      {accountNotice.text}
                    </div>
                  )}
                  <div className="profile-account-actions">
                    <button className="btn" onClick={handleLogout}>
                      Log out
                    </button>
                    <button className="btn btn-danger" onClick={handleDeleteAccount}>
                      <span className="material-symbols-outlined" aria-hidden="true">
                        delete
                      </span>
                      Delete account
                    </button>
                  </div>
                </div>
              </section>
            )}
          </div>
        )}

        {activeView === 'chat' ? (
          <>
            <div id="chat-box" ref={chatBoxRef}>
              {messages.length === 0 && (
                <div className="empty-state" id="empty-state">
                  <div className="hero">What can I help with?</div>
                  Attach an <b>image</b>, <b>PDF</b>, or <b>text file</b> using the 📎 button,
                  add a message, and send.
                </div>
              )}

              {messages.map((message, index) => (
                <MessageRow
                  key={message.id}
                  message={message}
                  continuedAssistant={
                    isAssistantRole(message.role) &&
                    hasVisibleAssistantInCurrentTurn(messages, index)
                  }
                  onResend={(content) => sendChat(content, false)}
                  onRetry={handleRetry}
                  onChartLoad={scrollChatToBottom}
                />
              ))}
            </div>

            <div className="chat-footer">
              {file && (
                <div className="file-chip" id="file-chip">
                  <span>📎</span>
                  <span id="file-name-display">{file.name}</span>
                  <span className="file-chip-hint">Sent with your message</span>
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
                <label
                  className="attach"
                  htmlFor="upload-file"
                  title="Attach an image, PDF, or text file"
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    attach_file
                  </span>
                </label>
                <input
                  type="file"
                  id="upload-file"
                  accept=".txt,.md,.pdf,.png,.jpg,.jpeg,.webp,text/plain,text/markdown,application/pdf,image/png,image/jpeg,image/webp"
                  className="hidden"
                  ref={fileInputRef}
                  onChange={handleFileChange}
                />
                <textarea
                  id="chat-input"
                  ref={inputRef}
                  rows={1}
                  placeholder="Ask anything, or attach a file..."
                  value={input}
                  onChange={(event) => setInput(event.target.value)}
                  onKeyDown={handleKeyDown}
                />
                <button className="send-btn" onClick={() => sendChat()} aria-label="Send">
                  <span className="material-symbols-outlined" aria-hidden="true">
                    arrow_upward
                  </span>
                </button>
              </div>

              <div className="disclaimer">
                Attach images, PDFs, or text files to your message. Shift + Enter for a new
                line.
              </div>
            </div>
          </>
        ) : activeView === 'profile' && profileSection === 'library' ? (
          <div className="library-view">
            <div className="library-panel">
              <div className="library-header">
                <div>
                  <div className="library-title serif-accent">Your <em>library</em></div>
                  <div className="library-subtitle">
                    Your uploaded documents. Select a file to remove it from the knowledge base.
                  </div>
                </div>
                <div className="library-header-buttons">
                  <input
                    ref={libraryFileInputRef}
                    type="file"
                    accept=".txt,.md,.csv,.pdf,text/plain,text/markdown,text/csv,application/pdf"
                    className="hidden"
                    onChange={handleLibraryFileChange}
                  />
                  <button
                    className="library-upload-btn"
                    onClick={() => libraryFileInputRef.current?.click()}
                    disabled={libraryUploading}
                  >
                    <span className="material-symbols-outlined" aria-hidden="true">
                      upload_file
                    </span>
                    {libraryUploading ? 'Uploading…' : 'Upload file'}
                  </button>
                  <button className="library-refresh-btn" onClick={loadLibrary} disabled={libraryLoading}>
                    <span className="material-symbols-outlined" aria-hidden="true">
                      refresh
                    </span>
                    {libraryLoading ? 'Loading…' : 'Refresh'}
                  </button>
                </div>
              </div>

              {libraryNotice.text && (
                <div className={`library-notice${libraryNotice.error ? ' error' : ''}`} role="status">
                  {libraryNotice.text}
                </div>
              )}

              {libraryLoading && libraryItems.length === 0 ? (
                <div className="library-empty">Loading files…</div>
              ) : libraryItems.length === 0 ? (
                <div className="library-empty">No files in your library yet.</div>
              ) : (
                <ul className="library-list">
                  {libraryItems.map((item) => (
                    <li key={item.filename}>
                      <label className={`library-item${selectedLibraryFile === item.filename ? ' selected' : ''}`}>
                        <input
                          type="radio"
                          name="library-file"
                          className="library-tick"
                          checked={selectedLibraryFile === item.filename}
                          onChange={() => setSelectedLibraryFile(item.filename)}
                        />
                        <span className="library-file-icon" aria-hidden="true">📄</span>
                        <span className="library-file-name">{item.filename}</span>
                        <span className="library-file-meta">
                          {item.chunks} {item.chunks === 1 ? 'chunk' : 'chunks'}
                        </span>
                        <button
                          type="button"
                          className="library-item-delete"
                          aria-label={`Delete ${item.filename}`}
                          onClick={(event) => {
                            event.stopPropagation();
                            setSelectedLibraryFile(item.filename);
                            handleDeleteLibraryFile();
                          }}
                        >
                          ✕
                        </button>
                      </label>
                    </li>
                  ))}
                </ul>
              )}

              <div className="library-actions">
                <button
                  className="library-delete-btn"
                  onClick={handleDeleteLibraryFile}
                  disabled={!selectedLibraryFile || !!deletingLibraryFile}
                >
                  {deletingLibraryFile ? (
                    'Deleting…'
                  ) : (
                    <>
                      <span className="material-symbols-outlined" aria-hidden="true">
                        delete
                      </span>
                      Delete selected file
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        ) : activeView === 'profile' && profileSection === 'applications' ? (
          <div className="applications-view">
            <div className="applications-panel">
              <div className="applications-header">
                <div>
                  <div className="library-title serif-accent">Your <em>applications</em></div>
                  <div className="library-subtitle">
                    {applications.length} tracked applications. Filter the view, update a status
                    inline, or export what you see.
                  </div>
                </div>
                <div className="library-header-buttons">
                  <button
                    className="library-refresh-btn"
                    onClick={loadApplications}
                    disabled={applicationsLoading}
                  >
                    {applicationsLoading ? 'Loading…' : 'Refresh'}
                  </button>
                </div>
              </div>

              {applicationsNotice.text && (
                <div
                  className={`library-notice${applicationsNotice.error ? ' error' : ''}`}
                  role="status"
                >
                  {applicationsNotice.text}
                </div>
              )}

              {applicationsLoading && applications.length === 0 ? (
                <div className="library-empty">Loading applications…</div>
              ) : applications.length === 0 ? (
                <div className="library-empty">No job applications tracked yet.</div>
              ) : (
                <>
                  <div className="applications-toolbar">
                    <div className="app-search-wrap">
                      <span className="material-symbols-outlined app-search-icon" aria-hidden="true">
                        search
                      </span>
                      <input
                        type="search"
                        className="applications-search"
                        placeholder="Search company, role, or notes…"
                        value={applicationsSearch}
                        onChange={(event) => setApplicationsSearch(event.target.value)}
                        aria-label="Search applications"
                      />
                    </div>
                    <select
                      className="applications-filter"
                      value={applicationsStatusFilter}
                      onChange={(event) => setApplicationsStatusFilter(event.target.value)}
                      aria-label="Filter by status"
                    >
                      <option value="">All statuses</option>
                      {applicationStatusOptions.map((status) => (
                        <option key={status} value={status}>
                          {status}
                        </option>
                      ))}
                    </select>
                    <select
                      className="applications-filter"
                      value={applicationsTrackFilter}
                      onChange={(event) => setApplicationsTrackFilter(event.target.value)}
                      aria-label="Filter by role track"
                    >
                      <option value="">All tracks</option>
                      {applicationTrackOptions.map((track) => (
                        <option key={track} value={track}>
                          {track}
                        </option>
                      ))}
                    </select>
                    <select
                      className="applications-filter"
                      value={applicationsSourceFilter}
                      onChange={(event) => setApplicationsSourceFilter(event.target.value)}
                      aria-label="Filter by source"
                    >
                      <option value="">All sources</option>
                      {applicationSourceOptions.map((source) => (
                        <option key={source} value={source}>
                          {source}
                        </option>
                      ))}
                    </select>
                    <span className="applications-count" aria-live="polite">
                      {filteredApplications.length} / {applications.length}
                    </span>
                    <button
                      type="button"
                      className="applications-export-btn"
                      onClick={exportApplicationsCsv}
                      disabled={filteredApplications.length === 0}
                    >
                      Export CSV
                    </button>
                  </div>

                  {filteredApplications.length === 0 ? (
                    <div className="library-empty">No applications match these filters.</div>
                  ) : (
                    <div className="applications-table-wrap">
                      <table className="applications-table">
                        <thead>
                          <tr>
                            <th>Company</th>
                            <th>Role</th>
                            <th>Track</th>
                            <th>Status</th>
                            <th>Source</th>
                            <th>Applied</th>
                            <th>Notes</th>
                            <th>Link</th>
                            <th aria-label="Actions" />
                          </tr>
                        </thead>
                        <tbody>
                          {pagedApplications.map((application) => {
                            const notesExpanded = expandedApplicationId === application.id;
                            return (
                              <tr key={application.id}>
                                <td className="cell-company" title={application.company || 'Untitled'}>
                                  {application.company || 'Untitled'}
                                </td>
                                <td className="cell-role" title={application.role || ''}>
                                  {application.role || '—'}
                                </td>
                                <td>
                                  <span className="applications-chip">
                                    {application.role_track || 'Other'}
                                  </span>
                                </td>
                                <td>
                                  <select
                                    className={`application-status ${applicationStatusClass(application.status)}`}
                                    value={application.status || ''}
                                    onChange={(event) =>
                                      handleApplicationStatusChange(
                                        application,
                                        event.target.value,
                                      )
                                    }
                                    disabled={savingApplicationId === application.id}
                                    aria-label={`Status for ${application.company || 'application'}`}
                                  >
                                    {!APPLICATION_STATUSES.includes(application.status) && (
                                      <option value={application.status || ''}>
                                        {application.status || 'Unknown'}
                                      </option>
                                    )}
                                    {APPLICATION_STATUSES.map((status) => (
                                      <option key={status} value={status}>
                                        {status}
                                      </option>
                                    ))}
                                  </select>
                                </td>
                                <td>
                                  <span className="applications-chip">
                                    {application.source || 'Other'}
                                  </span>
                                </td>
                                <td className="cell-date">
                                  {application.date_applied || '—'}
                                </td>
                                <td className={`applications-notes${notesExpanded ? ' expanded' : ''}`}>
                                  <button
                                    type="button"
                                    className="applications-notes-btn"
                                    onClick={() =>
                                      setExpandedApplicationId((id) =>
                                        id === application.id ? null : application.id,
                                      )
                                    }
                                    title={
                                      notesExpanded
                                        ? 'Click to collapse notes'
                                        : application.notes || 'No notes'
                                    }
                                    disabled={!application.notes}
                                    aria-expanded={notesExpanded}
                                  >
                                    {application.notes || '—'}
                                  </button>
                                </td>
                                <td className="cell-link">
                                  {application.job_url ? (
                                    <a
                                      href={application.job_url}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                    >
                                      Open
                                    </a>
                                  ) : (
                                    <span className="applications-muted">—</span>
                                  )}
                                </td>
                                <td className="cell-actions">
                                  <button
                                    type="button"
                                    className="application-delete-btn"
                                    onClick={() => handleDeleteApplication(application)}
                                    disabled={deletingApplicationId === application.id}
                                    aria-label={`${deletingApplicationId === application.id ? 'Deleting' : 'Delete'} ${application.company || 'application'}`}
                                    title={`${deletingApplicationId === application.id ? 'Deleting' : 'Delete'} ${application.company || 'application'}`}
                                  >
                                    <span className="material-symbols-outlined" aria-hidden="true">
                                      delete
                                    </span>
                                  </button>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {filteredApplications.length > 0 && (
                    <nav className="applications-pagination" aria-label="Application pages">
                      <button
                        type="button"
                        className="application-page-btn"
                        onClick={() => setApplicationsPage((page) => Math.max(1, page - 1))}
                        disabled={currentApplicationsPage === 1}
                      >
                        <span className="material-symbols-outlined" aria-hidden="true">
                          chevron_left
                        </span>
                        Previous
                      </button>
                      <span aria-live="polite">
                        Page {currentApplicationsPage} of {applicationsPageCount} · Showing{' '}
                        {(currentApplicationsPage - 1) * APPLICATIONS_PER_PAGE + 1}–
                        {Math.min(
                          currentApplicationsPage * APPLICATIONS_PER_PAGE,
                          filteredApplications.length,
                        )}{' '}
                        of {filteredApplications.length}
                      </span>
                      <button
                        type="button"
                        className="application-page-btn"
                        onClick={() =>
                          setApplicationsPage((page) =>
                            Math.min(applicationsPageCount, page + 1),
                          )
                        }
                        disabled={currentApplicationsPage === applicationsPageCount}
                      >
                        Next
                        <span className="material-symbols-outlined" aria-hidden="true">
                          chevron_right
                        </span>
                      </button>
                    </nav>
                  )}
                </>
              )}
            </div>
          </div>
        ) : null}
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
    if (
      isAssistantRole(previous.role) &&
      (previous.typing || normalizeText(previous.content).trim())
    ) {
      return true;
    }
  }
  return false;
}

function isAssistantRole(role) {
  return role === 'assistant' || role === 'ai';
}

function normalizeChartUrls(content, chartUrls) {
  const candidates = [];
  if (Array.isArray(chartUrls)) candidates.push(...chartUrls);
  else if (typeof chartUrls === 'string') candidates.push(chartUrls);
  if (Array.isArray(content) && content.length === 2 && typeof content[1] === 'string') {
    candidates.push(content[1]);
  }
  return [...new Set(candidates.filter((url) => typeof url === 'string' && url.trim()))];
}

function normalizeAssistantMessage(content, chartUrls = []) {
  const isResponseTuple = Array.isArray(content) && content.length === 2;
  return {
    content: normalizeText(isResponseTuple ? content[0] : content),
    chartUrls: normalizeChartUrls(content, chartUrls),
  };
}

function MessageRow({ message, continuedAssistant, onResend, onRetry, onChartLoad }) {
  if (message.role === 'user') {
    return (
      <div className="msg-row user">
        <div className="chat-msg user">
          <div className="message-text">{message.content}</div>
          {message.attachmentName && (
            <div className="msg-attachment">📎 {message.attachmentName}</div>
          )}
        </div>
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

  if (isAssistantRole(message.role)) {
    if (!message.typing && !normalizeText(message.content).trim() && (message.chartUrls?.length ?? 0) === 0) return null;

    if (message.typing) {
      return (
        <div className={`chat-msg ai typing${continuedAssistant ? ' continuation' : ''}`}>
          {message.isSearching && (
            <div className="searching-pill" role="status" aria-live="polite">
              🔍 Searching web for "{message.searchQuery}"...
            </div>
          )}
          {message.content}
        </div>
      );
    }

    return (
      <div
        className={`chat-msg ai${continuedAssistant ? ' continuation' : ''}`}
      >
        <div dangerouslySetInnerHTML={{ __html: renderMarkdown(message.content) }} />
        {message.chartUrls?.map((url) => (
          <GeneratedChart key={url} chartUrl={url} onLoad={onChartLoad} />
        ))}
        {message.sources?.length > 0 && <SourceChips sources={message.sources} />}
      </div>
    );
  }

  if (message.role === 'error') {
    return (
      <div className="chat-msg error">
        {message.content}
        {message.errorId && (
          <span className="chat-error-ref">(Ref: {message.errorId})</span>
        )}
        {message.retryText && (
          <button type="button" className="retry-btn" onClick={() => onRetry(message)}>
            ↻ Retry
          </button>
        )}
      </div>
    );
  }

  return null;
}

function SourceChips({ sources }) {
  const validSources = sources.filter((source) => {
    try {
      const url = new URL(source.url);
      return url.protocol === 'http:' || url.protocol === 'https:';
    } catch {
      return false;
    }
  });
  if (validSources.length === 0) return null;

  return (
    <details className="source-dropdown">
      <summary>Sources</summary>
      <ul className="source-list">
        {validSources.map((source) => {
          const url = new URL(source.url);
          return (
            <li key={source.url}>
              <a
                className="source-link"
                href={source.url}
                target="_blank"
                rel="noopener noreferrer"
                title={source.url}
              >
                {source.title || url.hostname}
              </a>
            </li>
          );
        })}
      </ul>
    </details>
  );
}

function GeneratedChart({ chartUrl, onLoad }) {
  const [chartError, setChartError] = useState('');

  useEffect(() => {
    setChartError('');
  }, [chartUrl]);

  if (chartError) return <div className="chat-chart-notice">{chartError}</div>;

  return (
    <div className="chat-chart-wrap">
      <img
        className="chat-chart"
        src={getChartImageUrl(chartUrl)}
        alt="Generated chart"
        onLoad={onLoad}
        onError={() => setChartError('This chart is no longer available. Ask me to generate it again.')}
      />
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
