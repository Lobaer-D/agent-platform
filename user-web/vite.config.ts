import type { IncomingMessage } from 'node:http';
import { createRequire } from 'node:module';
import path from 'path';

import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig, normalizePath } from 'vite';
import { viteStaticCopy } from 'vite-plugin-static-copy';
import svgr from 'vite-plugin-svgr';

const require = createRequire(import.meta.url);
const vadRoot = path.dirname(require.resolve('@ricky0123/vad-web'));
const ortRoot = path.dirname(
	createRequire(require.resolve('@ricky0123/vad-web')).resolve('onnxruntime-web'),
);

/**
 * The SPA route /chat/... shares a prefix with the backend /chat API. A
 * browser navigation (deep link, logout reload) must be served the SPA shell,
 * not proxied; API calls from the app keep their JSON Accept header.
 */
function bypassSpaNavigation(req: IncomingMessage) {
	if ((req.headers.accept ?? '').includes('text/html')) return '/index.html';
}

export default defineConfig({
	plugins: [
		react(),
		tailwindcss(),
		svgr(),
		viteStaticCopy({
			targets: [
				{
					src: normalizePath(path.join(vadRoot, 'vad.worklet.bundle.min.js')),
					dest: 'voice',
					rename: { stripBase: true },
				},
				{
					src: normalizePath(path.join(vadRoot, 'silero_vad_v5.onnx')),
					dest: 'voice',
					rename: { stripBase: true },
				},
				{
					src: normalizePath(path.join(ortRoot, 'ort-wasm-simd-threaded.{mjs,wasm}')),
					dest: 'voice',
					rename: { stripBase: true },
				},
			],
		}),
	],
	server: {
		port: 5173,
		proxy: Object.fromEntries(
			[
				'/api', '/agent', '/sessions', '/chat', '/credential', '/model',
				'/embedding-model', '/tts-model', '/asr-model', '/asr', '/realtime',
				'/mcp', '/skill', '/workspace', '/health', '/hub', '/schedule',
				'/sop', '/knowledge_bases', '/voice-profile',
			].map((prefix) => [
				prefix,
				{
					target: 'http://localhost:8000',
					changeOrigin: true,
					bypass: bypassSpaNavigation,
				},
			]),
		),
	},
	resolve: {
		alias: {
			'@': path.resolve(__dirname, './src'),
			'next/navigation': path.resolve(__dirname, './src/lib/next-navigation-shim.ts'),
		},
	},
	optimizeDeps: {
		include: ['mime-types'],
	},
});
