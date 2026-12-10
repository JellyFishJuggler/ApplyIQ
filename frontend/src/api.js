// Same origin in production (FastAPI serves the built app). During development
// Vite proxies these paths to FastAPI, so the browser still sees one origin.
const API_URL = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '');

async function request(path, options = {}) {
  const response = await fetch(`${API_URL}${path}`, {
    credentials: 'include',
    ...options,
  });
  const responseBody = await response.text();
  let data;
  try {
    data = responseBody ? JSON.parse(responseBody) : {};
  } catch {
    data = { detail: responseBody.replace(/^Error:\s*/, '') };
  }

  if (response.status === 401 && path !== '/logout') {
    fetch(`${API_URL}/logout`, { method: 'POST', credentials: 'include' }).catch(() => {});
    window.dispatchEvent(new Event('auth:expired'));
  }

  return {
    ok: response.ok,
    status: response.status,
    data,
  };
}

export function getSession() {
  return request('/me');
}

export function connectGmail() {
  return request('/auth/gmail/connect');
}

export function syncGmail() {
  return request('/gmail/sync', { method: 'POST' });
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

export function deleteUser(username) {
  return request(`/user/${encodeURIComponent(username)}`, { method: 'DELETE' });
}

export function getLibrary() {
  return request('/library');
}

export function getChartImageUrl(path) {
  return `${API_URL}${path}`;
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
