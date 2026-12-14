import { defineConfig } from 'vite';

// Development/preview convenience only. Production hosting supplies its own proxy.
const proxy = { '/api': { target: process.env.BACKEND_URL ?? 'http://127.0.0.1:8000', changeOrigin: true } };
export default defineConfig({
  server: { proxy, strictPort: true },
  preview: { proxy, strictPort: true },
});
