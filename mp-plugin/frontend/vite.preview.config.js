import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
export default defineConfig({ plugins: [vue()], build: { outDir: '/tmp/hz-preview', emptyOutDir: true, rollupOptions: { input: 'preview.html' } } })
