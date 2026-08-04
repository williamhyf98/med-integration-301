import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  base: '/dialogue/',
  server: {
    // Allow access via gateway Host header
    allowedHosts: true,
    host: '0.0.0.0',
    port: 5140,
    proxy: {
      '/api/dialogue': {
        target: 'http://127.0.0.1:8110',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api\/dialogue/, ''),
      },
      // backward-compatible direct /api when not behind gateway
      '/api': {
        target: 'http://127.0.0.1:8110',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
