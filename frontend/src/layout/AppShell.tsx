import type { ReactNode } from "react";
import { Activity, LogOut, Radio, RefreshCw, Search, Settings2 } from "lucide-react";
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import {
  Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList,
  BreadcrumbPage, BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import { Separator } from "@/components/ui/separator";
import { AppSidebar, type SubNav } from "./app-sidebar";

import type { Screen } from "../lib/routes";
export type { Screen } from "../lib/routes";
export type { SubNav };

export const NAV: { id: Screen; label: string; icon: typeof Search }[] = [
  { id: "explore", label: "探索", icon: Search },
  { id: "channels", label: "频道", icon: Radio },
  { id: "tasks", label: "任务", icon: Activity },
  { id: "settings", label: "设置", icon: Settings2 },
];

const SUB_LABELS: Record<string, string> = {
  movie: "电影", tv: "剧集", calendar: "追剧日历", rankings: "榜单", subscribed: "已订阅",
  matched: "已匹配", transferable: "可转存", processed: "已处理", unmatched: "未匹配",
  download: "下载", upload: "上传", failed: "失败",
  ttd: "TTD", channel: "频道", sites: "渠道", emby: "Emby", tmdb: "TMDB",
  pan115: "115 网盘", gopeed: "Gopeed", general: "通用",
};

export function Logo() {
  return <span className="brand-mark"><svg viewBox="0 0 64 64" aria-hidden="true"><path d="M6 32C14 16 24 10 32 10s18 6 26 22C50 48 40 54 32 54S14 48 6 32Z" /><circle cx="32" cy="32" r="7" /></svg></span>;
}

type Props = {
  screen: Screen;
  detailOpen: boolean;
  sub: SubNav;
  onNavigate: (screen: Screen) => void;
  onRefresh: () => void;
  onLogout: () => void;
  children: ReactNode;
};

/** 官方 sidebar-07 外壳：可折叠侧边栏 + 面包屑顶栏，手机顶栏 + 底部导航。 */
export function AppShell({ screen, detailOpen, sub, onNavigate, onRefresh, onLogout, children }: Props) {
  const current = NAV.find(n => n.id === screen);
  const subId = screen === "explore" ? sub.exploreTab
    : screen === "channels" ? sub.channelTab
    : screen === "tasks" ? sub.taskGroup : sub.settingsGroup;
  return (
    <div className="horizon-shell">
      <SidebarProvider>
        <AppSidebar screen={screen} detailOpen={detailOpen}
          onNavigate={onNavigate} onRefresh={onRefresh} onLogout={onLogout} />
        <SidebarInset>
          <header className="flex h-16 shrink-0 items-center gap-2 border-b border-border/60 px-4">
            <SidebarTrigger className="-ml-1 sidebar-trigger" />
            <Separator orientation="vertical" className="mr-2 hidden h-4 md:block" />
            <button className="top-brand md:hidden" onClick={() => onNavigate("explore")}><Logo /><span>视界 Horizon</span></button>
            <Breadcrumb className="hidden md:block">
              <BreadcrumbList>
                <BreadcrumbItem>
                  <BreadcrumbLink href="#" onClick={e => { e.preventDefault(); onNavigate(screen); }}>
                    {detailOpen ? "详情" : current?.label}
                  </BreadcrumbLink>
                </BreadcrumbItem>
                {!detailOpen && SUB_LABELS[subId] && <>
                  <BreadcrumbSeparator />
                  <BreadcrumbItem><BreadcrumbPage>{SUB_LABELS[subId]}</BreadcrumbPage></BreadcrumbItem>
                </>}
              </BreadcrumbList>
            </Breadcrumb>
            <div className="top-actions md:hidden">
              <span className="online-dot">在线</span>
              <button className="icon-button" aria-label="刷新数据" onClick={onRefresh}><RefreshCw /></button>
              <button className="icon-button" aria-label="退出登录" onClick={onLogout}><LogOut /></button>
            </div>
          </header>
          <main className="main-content">{children}</main>
        </SidebarInset>
      </SidebarProvider>
      <nav className="bottom-nav" aria-label="主导航">
        {NAV.map(item => { const Icon = item.icon; return (
          <button key={item.id} aria-current={screen === item.id ? "page" : undefined}
            className={screen === item.id ? "active" : ""} onClick={() => onNavigate(item.id)}>
            <Icon /><span>{item.label}</span>
          </button>); })}
      </nav>
    </div>
  );
}
