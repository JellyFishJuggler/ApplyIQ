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

export function sendChat(message, threadId) {
  return request('/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, thread_id: threadId }),
  });
}

export function uploadFile(file) {
  const formData = new FormData();
  formData.append('file', file);

  return request('/upload', {
    method: 'POST',
    body: formData,
  });
}

export function deleteUser(username) {
  return request(`/user/${encodeURIComponent(username)}`, { method: 'DELETE' });
}
