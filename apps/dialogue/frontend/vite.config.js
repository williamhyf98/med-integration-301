import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))

/** Serve /war_trauma/* from public (same absolute URL as med-trauma / gateway). */
function serveWarTraumaAssets() {
  return {
    name: 'serve-war-trauma-assets',
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const url = req.url?.split('?')[0] || ''
        if (!url.startsWith('/war_trauma/')) return next()
        const filePath = path.join(__dirname, 'public', url)
        if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) return next()
        const ext = path.extname(filePath).toLowerCase()
        const mime = {
          '.png': 'image/png',
          '.jpg': 'image/jpeg',
          '.jpeg': 'image/jpeg',
          '.gif': 'image/gif',
          '.webp': 'image/webp',
          '.svg': 'image/svg+xml',
        }
        res.statusCode = 200
        res.setHeader('Content-Type', mime[ext] || 'application/octet-stream')
        fs.createReadStream(filePath).pipe(res)
      })
    },
  }
}

const fePort = Number(process.env.DIALOGUE_FRONTEND_PORT || process.env.FRONTEND_PORT || 5140)
const bePort = Number(process.env.DIALOGUE_BACKEND_PORT || process.env.SERVE_PORT || 8110)
const beTarget = `http://127.0.0.1:${bePort}`

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), serveWarTraumaAssets()],
  base: '/dialogue/',
  server: {
    // Allow access via gateway Host header
    allowedHosts: true,
    host: '0.0.0.0',
    port: fePort,
    strictPort: true,
    proxy: {
      '/api/dialogue': {
        target: beTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api\/dialogue/, ''),
      },
      // backward-compatible direct /api when not behind gateway
      '/api': {
        target: beTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
