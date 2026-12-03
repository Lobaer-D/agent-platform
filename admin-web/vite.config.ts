import react from '@vitejs/plugin-react';
import path from 'node:path';
import { defineConfig } from 'vite';

const target = 'http://localhost:8000';
const prefixes = [
  '/api', '/agent', '/sessions', '/chat', '/credential', '/model',
  '/embedding-model', '/tts-model', '/asr-model', '/realtime', '/mcp', '/skill',
  '/workspace', '/knowledge_bases', '/hub', '/voice-profile', '/health',
];

export default defineConfig({
  base: '/admin/',
  plugins: [react()],
  resolve: { alias: { '@': path.resolve(__dirname, './src') } },
  server: {
    port: 5174,
    proxy: Object.fromEntries(
      prefixes.map((prefix) => [prefix, { target, changeOrigin: true }]),
    ),
  },
});
