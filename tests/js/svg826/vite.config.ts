import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  root: new URL('.', import.meta.url).pathname,
  publicDir: process.env.SVG826_PUBLIC || 'public',
  plugins: [react()],
  resolve: { dedupe: ['react', 'react-dom'] },
  optimizeDeps: { exclude: ['@tldraw/assets/imports.vite'] },
  server: { host: '127.0.0.1', port: 8766, strictPort: true },
})
