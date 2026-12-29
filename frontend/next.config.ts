import path from "path";
import type { NextConfig } from "next";

// NEXT_PUBLIC_MOCK=1 是 UI 预览构建：接口走 src/mock.ts 模拟数据。
// 其它构建把 src/mock 指到空占位，模拟数据不进生产包。
const mockEnabled = process.env.NEXT_PUBLIC_MOCK === "1";

const nextConfig: NextConfig = {
  // 静态导出到 frontend/dist，保持后端静态托管与预览站产物路径不变。
  output: "export",
  distDir: "dist",
  images: { unoptimized: true },
  turbopack: mockEnabled
    ? {}
    : {
        resolveAlias: {
          "@/src/mock": "./src/mock-stub.ts",
        },
      },
  webpack: (config) => {
    if (!mockEnabled) {
      config.resolve.alias = {
        ...config.resolve.alias,
        [path.resolve(__dirname, "src/mock.ts")]: path.resolve(
          __dirname,
          "src/mock-stub.ts"
        ),
      };
    }
    return config;
  },
};

export default nextConfig;
