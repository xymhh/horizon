import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import federation from '@originjs/vite-plugin-federation'

// 与 MP 内置 Vue 插件（hrblocker 等）同一契约：
// get_render_mode() 返回 ("vue", "dist/assets")，宿主联邦加载 remoteEntry.js，
// 暴露 ./Config（设置页）与 ./Page（详情页，本插件只做设置，Page 为空占位）。
export default defineConfig({
  plugins: [
    vue(),
    federation({
      name: 'Horizon',
      filename: 'remoteEntry.js',
      exposes: {
        './Config': './src/Config.vue',
        './Page': './src/Page.vue',
      },
      shared: ['vue'],
    }),
  ],
  build: {
    target: 'esnext',
    minify: false,
    cssCodeSplit: true,
    outDir: '../plugins.v3/horizon/dist',
    emptyOutDir: true,
    rollupOptions: {
      output: { format: 'esm' },
    },
  },
})
