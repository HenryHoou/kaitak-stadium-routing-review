import { defineConfig } from 'vite'
import { cpSync, existsSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
const apiOrigin = process.env.KAITAK_API_ORIGIN ?? 'http://127.0.0.1:8010'
const rootAssembly = fileURLToPath(new URL('../../../m5_dashboard/public/assembly/', import.meta.url))
const localAssembly = fileURLToPath(new URL('./public/assembly/', import.meta.url))
const modelFile = 'direct-pitch/Model-additions-north_end.json'
const useRootAssembly = !existsSync(resolve(localAssembly, modelFile)) && existsSync(resolve(rootAssembly, modelFile))

// The dashboard talks to M2 only (REST + WebSocket). In development Vite proxies to the M2 service.
export default defineConfig({
  plugins: useRootAssembly ? [{
    name: 'course-assembly-from-repository-root',
    writeBundle({ dir }) { cpSync(rootAssembly, resolve(dir, 'assembly'), { recursive: true }) },
  }] : [],
  server: {
    port: 5180,
    proxy: {
      '/api': apiOrigin,
      '/m1': apiOrigin,
      ...(useRootAssembly ? { '/assembly': apiOrigin } : {}),
      '/ws': { target: apiOrigin.replace(/^http/,'ws'), ws: true },
    },
  },
  build: { target: 'es2022', chunkSizeWarningLimit: 1500 },
})
