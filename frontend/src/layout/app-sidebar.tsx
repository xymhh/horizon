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
  onNavigate: (screen: Screen) => void;
  onRefresh: () => void;
  onLogout: () => void;
}

export function AppSidebar({ screen, detailOpen, onNavigate, onRefresh, onLogout, ...props }: Props) {
  // 暂时不用子菜单：侧边栏只留四个主入口，页内页签照常切换。
  // SubNav 状态仍由 AppShell 维护（面包屑在用），以后恢复子菜单把 items 加回即可。
  const navMain = [
    { title: "探索", icon: Search, isActive: screen === "explore" && !detailOpen, onSelect: () => onNavigate("explore") },
    { title: "频道", icon: Radio, isActive: screen === "channels" && !detailOpen, onSelect: () => onNavigate("channels") },
    { title: "任务", icon: Activity, isActive: screen === "tasks" && !detailOpen, onSelect: () => onNavigate("tasks") },
    { title: "设置", icon: Settings2, isActive: screen === "settings" && !detailOpen, onSelect: () => onNavigate("settings") },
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
