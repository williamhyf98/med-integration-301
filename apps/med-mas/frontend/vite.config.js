import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 301 集成约定：
//   - Vite base = /med-mas/
//   - 开发端口 5175（避开 dialogue:5173 / trauma:5180）
//   - API 对外前缀 /api/med-mas → 代理时 rewrite 成后端 /api
const BACKEND_TARGET = process.env.VITE_BACKEND_TARGET || 'http://127.0.0.1:8081'

export default defineConfig({
  plugins: [react()],
  base: '/med-mas/',
  cacheDir: '.vite',
  server: {
    host: '0.0.0.0',
    port: 5175,
    allowedHosts: true,
    proxy: {
      // /api/med-mas/diagnosis/... → http://127.0.0.1:8081/api/diagnosis/...
      // /api/med-mas/healthz      → http://127.0.0.1:8081/healthz
      '/api/med-mas': {
        target: BACKEND_TARGET,
        changeOrigin: true,
        timeout: 600_000,
        proxyTimeout: 600_000,
        rewrite: (p) => {
          const rest = p.replace(/^\/api\/med-mas/, '') || '/'
          if (rest === '/healthz' || rest.startsWith('/healthz?')) return rest
          return `/api${rest}`
        },
      },
      '/static': {
        target: BACKEND_TARGET,
        changeOrigin: true,
      },
      '/healthz': {
        target: BACKEND_TARGET,
        changeOrigin: true,
      },
    },
  },
})
