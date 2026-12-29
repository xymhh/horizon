"use client";

import dynamic from "next/dynamic";

// 视界是 hash 路由的单页应用（静态导出托管在后端/预览站），
// 初始路由读 window.location.hash，关闭 SSR 避免水合不一致，逻辑与原 SPA 一致。
const App = dynamic(() => import("@/src/App"), {
  ssr: false,
  loading: () => (
    <div className="boot-screen">
      <span>视界 Horizon 加载中…</span>
    </div>
  ),
});

export default function Page() {
  return <App />;
}
