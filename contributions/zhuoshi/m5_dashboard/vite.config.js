import { defineConfig } from 'vite'
const apiOrigin = process.env.KAITAK_API_ORIGIN ?? 'http://127.0.0.1:8010'

// The dashboard talks to M2 only (REST + WebSocket). In development Vite proxies to the M2 service.
export default defineConfig({
  server: {
    port: 5180,
    proxy: {
      '/api': apiOrigin,
      '/m1': apiOrigin,
      '/ws': { target: apiOrigin.replace(/^http/,'ws'), ws: true },
    },
  },
  build: { target: 'es2022', chunkSizeWarningLimit: 1500 },
})
