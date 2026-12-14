import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The site asks for /tiles/... and /api/... on its own origin (src/config.js). In production
// Caddy routes those paths (deploy/Caddyfile); here the dev and preview servers do the same,
// to the services that scripts/start.ps1 runs. Each prefix is removed before forwarding, so
// /api/stats/flood reaches the API as /stats/flood, just as Caddy's handle_path does.
const services = {
  '/tiles': { target: 'http://127.0.0.1:7800', changeOrigin: true, rewrite: (p) => p.replace(/^\/tiles/, '') },
  '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true, rewrite: (p) => p.replace(/^\/api/, '') },
};

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, strictPort: true, proxy: services },
  preview: { proxy: services },
  build: {
    // MapLibre is most of the bundle; keep it in its own long-cached chunk.
    rollupOptions: { output: { manualChunks: { maplibre: ['maplibre-gl'] } } },
    chunkSizeWarningLimit: 1100,
  },
});
