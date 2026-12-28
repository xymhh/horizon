import type { ReactNode } from "react";
import { Activity, LogOut, Radio, RefreshCw, Search, Settings2 } from "lucide-react";
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent,
  SidebarGroupLabel, SidebarHeader, SidebarInset, SidebarMenu, SidebarMenuButton,
  SidebarMenuItem, SidebarProvider, SidebarRail, SidebarTrigger,
} from "@/components/ui/sidebar";

export type Screen = "explore" | "channels" | "tasks" | "settings";

export const NAV: { id: Screen; label: string; icon: typeof Search }[] = [
  { id: "explore", label: "探索", icon: Search },
  { id: "channels", label: "频道", icon: Radio },
  { id: "tasks", label: "任务", icon: Activity },
  { id: "settings", label: "设置", icon: Settings2 },
];

export function Logo() {
  return <span className="brand-mark"><svg viewBox="0 0 64 64" aria-hidden="true"><path d="M6 32C14 16 24 10 32 10s18 6 26 22C50 48 40 54 32 54S14 48 6 32Z" /><circle cx="32" cy="32" r="7" /></svg></span>;
}

type Props = {
  screen: Screen;
  detailOpen: boolean;
  onNavigate: (screen: Screen) => void;
  onRefresh: () => void;
  onLogout: () => void;
  children: ReactNode;
};

/** shadcn-admin 式外壳：PC 可折叠侧边栏 + 顶栏，手机顶栏 + 底部导航。 */
export function AppShell({ screen, detailOpen, onNavigate, onRefresh, onLogout, children }: Props) {
  return (
    <div className="horizon-shell">
      <SidebarProvider>
        <Sidebar collapsible="icon">
          <SidebarHeader>
            <SidebarMenu><SidebarMenuItem>
              <SidebarMenuButton size="lg" onClick={() => onNavigate("explore")}>
                <Logo /><span className="font-semibold">视界 Horizon</span>
              </SidebarMenuButton>
            </SidebarMenuItem></SidebarMenu>
          </SidebarHeader>
          <SidebarContent>
            <SidebarGroup>
              <SidebarGroupLabel>主导航</SidebarGroupLabel>
              <SidebarGroupContent><SidebarMenu>
                {NAV.map(item => { const Icon = item.icon; return (
                  <SidebarMenuItem key={item.id}>
                    <SidebarMenuButton isActive={screen === item.id && !detailOpen} tooltip={item.label} onClick={() => onNavigate(item.id)}>
                      <Icon /><span>{item.label}</span>
                    </SidebarMenuButton>
                  </SidebarMenuItem>); })}
              </SidebarMenu></SidebarGroupContent>
            </SidebarGroup>
          </SidebarContent>
          <SidebarFooter>
            <SidebarMenu>
              <SidebarMenuItem><SidebarMenuButton tooltip="在线"><span className="online-dot" /><span>在线</span></SidebarMenuButton></SidebarMenuItem>
              <SidebarMenuItem><SidebarMenuButton tooltip="刷新数据" onClick={onRefresh}><RefreshCw /><span>刷新数据</span></SidebarMenuButton></SidebarMenuItem>
              <SidebarMenuItem><SidebarMenuButton tooltip="退出登录" onClick={onLogout}><LogOut /><span>退出登录</span></SidebarMenuButton></SidebarMenuItem>
            </SidebarMenu>
          </SidebarFooter>
          <SidebarRail />
        </Sidebar>
        <SidebarInset>
          <header className="topbar">
            <SidebarTrigger className="sidebar-trigger" />
            <button className="top-brand" onClick={() => onNavigate("explore")}><Logo /><span>视界 Horizon</span></button>
            <div className="top-actions">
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
