// =============================================================================
// api.js — Frontend API client for the Holkar chatbot.
//
// Thin wrapper around `fetch` that talks to the FastAPI backend. All functions
// send credentials (cookies) so the session cookie is forwarded automatically.
//
// Each exported function corresponds to one backend endpoint:
//   getSession()        — GET /me          (verify current session)
//   getConfig()         — GET /config         (runtime public config)
//   login()             — POST /login
//   loginWithGoogle()   — POST /auth/google
//   signup()            — POST /signup
//   verifyOtp()         — POST /verify-otp
//   logout()            — POST /logout
//   getThreads()        — GET /threads
//   createThread()      — POST /threads
//   getHistory()        — GET /history/:thread_id
//   getApplications()   — GET /api/applications
//   updateApplication() — PATCH /api/applications/:id
//   deleteApplication() — DELETE /api/applications/:id
//   deleteThread()      — DELETE /threads/:thread_id
//   sendChat()          — POST /chat
//   sendChatStream()    — POST /chat/stream  (SSE)
//   deleteUser()        — DELETE /user/:username
//   getLibrary()        — GET /library
//   uploadLibraryFile() — POST /library/upload
//   deleteLibraryFile() — DELETE /library/:filename
//   getChartImageUrl()  — build absolute URL for a chart image
//   deleteChartFile()   — DELETE /charts/:filename
// =============================================================================
// Same origin in production (FastAPI serves the built app). During development
// Vite proxies these paths to FastAPI, so the browser still sees one origin.
const API_URL = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '');
const CHAT_ERROR_FALLBACK =
  'Something went wrong while generating the response. Please retry.';

function createChatError(payload, fallback = CHAT_ERROR_FALLBACK) {
  const error = new Error(
    typeof payload?.error_message === 'string'
      ? payload.error_message
      : fallback,
  );
  error.errorCode =
    typeof payload?.error_code === 'string' ? payload.error_code : '';
  error.errorId = typeof payload?.error_id === 'string' ? payload.error_id : '';
  return error;
}

async function request(path, options = {}) {
  const { cache, ...fetchOptions } = options;
  const response = await fetch(`${API_URL}${path}`, {
    credentials: 'include',
    cache: cache ?? 'no-store',
    ...fetchOptions,
  });
  const responseBody = await response.text();
  const contentType = response.headers.get('content-type') || '';
  const isHtml = contentType.includes('text/html');
  let data;
  try {
    data = responseBody ? JSON.parse(responseBody) : {};
  } catch {
    data = { detail: responseBody.replace(/^Error:\s*/, '') };
  }

  if (isHtml) {
    data = {
      detail:
        'The server returned a web page instead of data. Check that the API proxy is configured.',
    };
  }

  if (response.status === 401 && path !== '/logout') {
    fetch(`${API_URL}/logout`, { method: 'POST', credentials: 'include' }).catch(() => {});
    window.dispatchEvent(new Event('auth:expired'));
  }

  return {
    ok: response.ok && !isHtml,
    status: response.status,
    data,
  };
}

export function getConfig() {
  return request('/config');
}

export function getSession() {
  return request('/me');
}

export function login(username, password) {
  return request('/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
}

export function signup(username, password, mail) {
  return request('/signup', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password, mail }),
  });
}

export function verifyOtp(username, otp) {
  return request('/verify-otp', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, otp }),
  });
}

export function loginWithGoogle(credential) {
  return request('/auth/google', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token: credential }),
  });
}

export function logout() {
  return request('/logout', { method: 'POST' });
}

export function getThreads() {
  return request('/threads');
}

export function createThread() {
  return request('/threads', { method: 'POST' });
}

export function getHistory(threadId) {
  return request(`/history/${encodeURIComponent(threadId)}`);
}

export function getApplications() {
  return request('/api/applications');
}

export function updateApplication(appId, updates) {
  return request(`/api/applications/${encodeURIComponent(appId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  });
}

export function deleteApplication(appId) {
  return request(`/api/applications/${encodeURIComponent(appId)}`, { method: 'DELETE' });
}

export function deleteThread(threadId) {
  return request(`/threads/${encodeURIComponent(threadId)}`, { method: 'DELETE' });
}

export function sendChat(message, threadId, file = null) {
  const formData = new FormData();
  formData.append('message', message);
  formData.append('thread_id', threadId);
  if (file) {
    formData.append('file', file);
  }

  return request('/chat', {
    method: 'POST',
    body: formData,
  });
}

export async function sendChatStream(message, threadId, file, onEvent) {
  const formData = new FormData();
  formData.append('message', message);
  formData.append('thread_id', threadId);
  if (file) formData.append('file', file);

  const response = await fetch(`${API_URL}/chat/stream`, {
    method: 'POST',
    credentials: 'include',
    body: formData,
  });

  if (!response.ok) {
    const responseBody = await response.text();
    let data;
    try {
      data = responseBody ? JSON.parse(responseBody) : {};
    } catch {
      data = { detail: responseBody.replace(/^Error:\s*/, '') };
    }

    if (response.status === 401) {
      fetch(`${API_URL}/logout`, { method: 'POST', credentials: 'include' }).catch(() => {});
      window.dispatchEvent(new Event('auth:expired'));
    }
    throw createChatError(data);
  }

  if (!response.body) {
    throw new Error('The server did not provide a streaming response.');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  function dispatchFrame(frame) {
    const data = frame
      .split(/\r?\n/)
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trimStart())
      .join('\n');
    if (!data) return;

    const event = JSON.parse(data);
    if (event.type === 'error') {
      throw createChatError(event);
    }
    onEvent(event);
  }

  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });

    let frameEnd = buffer.search(/\r?\n\r?\n/);
    while (frameEnd !== -1) {
      const separator = buffer.match(/\r?\n\r?\n/);
      dispatchFrame(buffer.slice(0, frameEnd));
      buffer = buffer.slice(frameEnd + separator[0].length);
      frameEnd = buffer.search(/\r?\n\r?\n/);
    }

    if (done) {
      if (buffer.trim()) dispatchFrame(buffer);
      break;
    }
  }
}

export function deleteUser(username) {
  return request(`/user/${encodeURIComponent(username)}`, { method: 'DELETE' });
}

export function getLibrary() {
  return request('/library');
}

export function getChartImageUrl(path) {
  if (!path) return '';
  if (/^https?:\/\//i.test(path)) return path;
  const normalized = path.startsWith('/') ? path : `/${path}`;
  return `${API_URL}${normalized}`;
}

export function deleteChartFile(chartUrl) {
  const filename = chartUrl.split('/').pop() || '';
  return request(`/charts/${encodeURIComponent(filename)}`, { method: 'DELETE' });
}

export function uploadLibraryFile(file) {
  const formData = new FormData();
  formData.append('file', file);
  return request('/library/upload', {
    method: 'POST',
    body: formData,
  });
}

export function deleteLibraryFile(filename) {
  return request(`/library/${encodeURIComponent(filename)}`, { method: 'DELETE' });
}
