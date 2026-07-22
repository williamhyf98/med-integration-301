import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  base: '/med-trauma/',
  cacheDir: '.vite',
  server: {
    allowedHosts: true,
    watch: {
      ignored: [
        '**/backend/**',
        '**/dist/**',
        '**/.git/**',
        '**/*.db',
        '**/*.db-journal',
        '**/*.db-wal',
        '**/*.db-shm',
      ],
    },
    proxy: {
      '/api/med-trauma': {
        target: 'http://127.0.0.1:8080',
        changeOrigin: true,
        timeout: 600_000,
        proxyTimeout: 600_000,
        rewrite: (path) => path.replace(/^\/api\/med-trauma/, ''),
      },
      '/api': {
        target: 'http://127.0.0.1:8080',
        changeOrigin: true,
        timeout: 600_000,
        proxyTimeout: 600_000,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
