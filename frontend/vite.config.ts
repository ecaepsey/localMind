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
      '/api': { target: BACKEND_DEV_URL, changeOrigin: true },
    },
  },
  test: {
    environment: 'node',
  },
})
