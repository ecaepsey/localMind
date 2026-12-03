/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The backend serves the compiled app from its package directory in production.
const BACKEND_STATIC_DIR = '../backend/src/localmind/static'
const BACKEND_DEV_URL = process.env.LOCALMIND_BACKEND_URL ?? 'http://127.0.0.1:8080'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    outDir: BACKEND_STATIC_DIR,
    emptyOutDir: true,
  },
  server: {
    proxy: {
      // The backend rejects state-changing requests whose Origin differs from the Host, so the
      // dev proxy presents them as coming from the backend's own origin.
      '/api': { target: BACKEND_DEV_URL, changeOrigin: true, headers: { origin: BACKEND_DEV_URL } },
    },
  },
  test: {
    environment: 'node',
  },
})
