import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 301 集成约定：
//   - Vite base = /med-mas/
//   - 开发端口 / 后端见仓库根 .env（MED_MAS_FRONTEND_PORT / MED_MAS_API_PORT）
//   - API 对外前缀 /api/med-mas → 代理时 rewrite 成后端 /api
const fePort = Number(process.env.MED_MAS_FRONTEND_PORT || 5142)
const BACKEND_TARGET = process.env.VITE_BACKEND_TARGET
  || `http://127.0.0.1:${process.env.MED_MAS_API_PORT || process.env.APP_PORT || 8112}`

export default defineConfig({
  plugins: [react()],
  base: '/med-mas/',
  cacheDir: '.vite',
  server: {
    host: '0.0.0.0',
    port: fePort,
    strictPort: true,
    allowedHosts: true,
    proxy: {
      // /api/med-mas/diagnosis/... → backend /api/diagnosis/...
      // /api/med-mas/healthz      → backend /healthz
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
