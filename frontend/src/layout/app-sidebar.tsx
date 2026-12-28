"use client"

import * as React from "react"
import { Activity, Radio, Search, Settings2 } from "lucide-react"

import { NavMain } from "./nav-main"
import { NavUser } from "./nav-user"
import { TeamSwitcher } from "./team-switcher"
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarHeader, SidebarRail,
} from "@/components/ui/sidebar"
import type { Screen } from "./AppShell"

export type SubNav = {
  exploreTab: string; channelTab: string; taskGroup: string; settingsGroup: string;
  onExploreTab: (id: string) => void; onChannelTab: (id: string) => void;
  onTaskGroup: (id: string) => void; onSettingsGroup: (id: string) => void;
}

type Props = React.ComponentProps<typeof Sidebar> & {
  screen: Screen;
  detailOpen: boolean;
  sub: SubNav;
  onNavigate: (screen: Screen) => void;
  onRefresh: () => void;
  onLogout: () => void;
}

export function AppSidebar({ screen, detailOpen, sub, onNavigate, onRefresh, onLogout, ...props }: Props) {
  const go = (s: Screen, fn?: () => void) => () => { fn?.(); onNavigate(s); };
  const navMain = [
    {
      title: "探索", icon: Search, isActive: screen === "explore" && !detailOpen, onSelect: go("explore"),
      items: [["movie", "电影"], ["tv", "剧集"], ["calendar", "追剧日历"], ["rankings", "榜单"], ["subscribed", "已订阅"]]
        .map(([id, title]) => ({ title, isActive: screen === "explore" && sub.exploreTab === id, onSelect: go("explore", () => sub.onExploreTab(id)) })),
    },
    {
      title: "频道", icon: Radio, isActive: screen === "channels" && !detailOpen, onSelect: go("channels"),
      items: [["matched", "已匹配"], ["transferable", "可转存"], ["processed", "已处理"], ["unmatched", "未匹配"]]
        .map(([id, title]) => ({ title, isActive: screen === "channels" && sub.channelTab === id, onSelect: go("channels", () => sub.onChannelTab(id)) })),
    },
    {
      title: "任务", icon: Activity, isActive: screen === "tasks" && !detailOpen, onSelect: go("tasks"),
      items: [["download", "下载"], ["upload", "上传"], ["failed", "失败"]]
        .map(([id, title]) => ({ title, isActive: screen === "tasks" && sub.taskGroup === id, onSelect: go("tasks", () => sub.onTaskGroup(id)) })),
    },
    {
      title: "设置", icon: Settings2, isActive: screen === "settings" && !detailOpen, onSelect: go("settings"),
      items: [["ttd", "TTD"], ["channel", "频道"], ["sites", "渠道"], ["emby", "Emby"], ["tmdb", "TMDB"], ["pan115", "115 网盘"], ["gopeed", "Gopeed"], ["general", "通用"]]
        .map(([id, title]) => ({ title, isActive: screen === "settings" && sub.settingsGroup === id, onSelect: go("settings", () => sub.onSettingsGroup(id)) })),
    },
  ];
  return (
    <Sidebar collapsible="icon" {...props}>
      <SidebarHeader>
        <TeamSwitcher onHome={() => onNavigate("explore")} />
      </SidebarHeader>
      <SidebarContent>
        <NavMain items={navMain} />
      </SidebarContent>
      <SidebarFooter>
        <NavUser onRefresh={onRefresh} onLogout={onLogout} />
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}
