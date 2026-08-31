import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const fePort = Number(process.env.MED_TRAUMA_FRONTEND_PORT || 5141)
const bePort = Number(process.env.MED_TRAUMA_API_PORT || process.env.API_PORT || 8111)
const beTarget = `http://127.0.0.1:${bePort}`

export default defineConfig({
  plugins: [react()],
  base: '/med-trauma/',
  cacheDir: '.vite',
  server: {
    host: '0.0.0.0',
    port: fePort,
    strictPort: true,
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
        target: beTarget,
        changeOrigin: true,
        timeout: 600_000,
        proxyTimeout: 600_000,
        rewrite: (path) => path.replace(/^\/api\/med-trauma/, ''),
      },
      '/api': {
        target: beTarget,
        changeOrigin: true,
        timeout: 600_000,
        proxyTimeout: 600_000,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
