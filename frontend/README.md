# 视界 Horizon 前端

Next.js（shadcn/ui base-nova preset b0）静态导出，产物 `dist/` 由后端 FastAPI 静态托管。
页面逻辑在 `src/`（hash 路由单页应用），shadcn 组件在 `components/ui/`，样式在 `app/globals.css`。

- 开发：`pnpm dev`（接口代理需后端在 8000 端口，见 next.config.ts 注释外手动配置）
- 模拟数据预览：`NEXT_PUBLIC_MOCK=1 pnpm dev`，不连生产
- 构建：`pnpm build`（生产包不含模拟数据）
- 测试：`pnpm test`
