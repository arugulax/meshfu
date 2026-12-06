import { defineConfig } from 'vite'
import { svelte } from '@sveltejs/vite-plugin-svelte'

// The built page goes into the Python package, which serves it: no Node.js at run time.
export default defineConfig({
  plugins: [svelte()],
  build: { outDir: '../meshfu/static', emptyOutDir: true, chunkSizeWarningLimit: 1500 },
  server: { proxy: { '/api': 'http://127.0.0.1:8200', '/ws': { target: 'ws://127.0.0.1:8200', ws: true } } },
})
