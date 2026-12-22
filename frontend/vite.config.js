import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const backendUrl = process.env.VITE_BACKEND_URL || 'http://127.0.0.1:8000';

// Keep the browser on the Vite origin during development and let the dev
// server forward API calls (and cookies) to FastAPI.
const apiRoutes = [
  '/auth',
  '/config',
  '/login',
  '/logout',
  '/signup',
  '/verify-otp',
  '/me',
  '/chat',
  '/history',
  '/threads',
  '/user',
  '/api',
  '/health',
  '/charts',
  '/library',
];

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: Object.fromEntries(
      apiRoutes.map((route) => [route, { target: backendUrl, changeOrigin: false }]),
    ),
  },
  envDir: '../',
});
