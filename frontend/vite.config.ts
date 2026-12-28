import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "path";
// VITE_MOCK=1 是 Cloudflare Pages 预览构建：接口走 src/mock.ts 模拟数据。
// 其它构建把 ./mock 指到空占位，模拟数据不进生产包。
const mockEnabled = process.env.VITE_MOCK === "1";
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: [
      { find: /^\.\/mock$/, replacement: path.resolve(__dirname, mockEnabled ? "./src/mock.ts" : "./src/mock-stub.ts") },
      { find: "@", replacement: path.resolve(__dirname, "./src") },
    ],
  },
  server: { host: "0.0.0.0", proxy: { "/api": "http://localhost:8000" } },
});
