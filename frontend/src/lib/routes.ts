export type Screen = "explore" | "channels" | "tasks" | "settings";
export type ExploreTab = "movie" | "tv" | "calendar" | "rankings" | "subscribed";
export type TaskGroup = "download" | "upload" | "failed";
export type ChannelTab = "matched" | "transferable" | "processed" | "unmatched";
export type Route = {
  screen: Screen;
  exploreTab: ExploreTab;
  taskGroup: TaskGroup;
  channelTab: ChannelTab;
  detail: { mediaType: "movie" | "tv"; tmdbId: number } | null;
};

const SCREENS: Screen[] = ["explore", "channels", "tasks", "settings"];
const EXPLORE_TABS: ExploreTab[] = ["movie", "tv", "calendar", "rankings", "subscribed"];
const TASK_GROUPS: TaskGroup[] = ["download", "upload", "failed"];
const CHANNEL_TABS: ChannelTab[] = ["matched", "transferable", "processed", "unmatched"];

export function parseRoute(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  const route: Route = { screen: "explore", exploreTab: "movie", taskGroup: "download", channelTab: "matched", detail: null };
  const tmdbId = Number(parts[2]);
  if (parts[0] === "detail" && (parts[1] === "movie" || parts[1] === "tv") && Number.isInteger(tmdbId) && tmdbId > 0) {
    route.detail = { mediaType: parts[1], tmdbId };
    return route;
  }
  if (SCREENS.includes(parts[0] as Screen)) route.screen = parts[0] as Screen;
  if (route.screen === "explore" && EXPLORE_TABS.includes(parts[1] as ExploreTab)) route.exploreTab = parts[1] as ExploreTab;
  if (route.screen === "tasks" && TASK_GROUPS.includes(parts[1] as TaskGroup)) route.taskGroup = parts[1] as TaskGroup;
  if (route.screen === "channels" && CHANNEL_TABS.includes(parts[1] as ChannelTab)) route.channelTab = parts[1] as ChannelTab;
  return route;
}

export function routeHash(route: Route): string {
  if (route.detail) return `#/detail/${route.detail.mediaType}/${route.detail.tmdbId}`;
  if (route.screen === "explore") return `#/explore/${route.exploreTab}`;
  if (route.screen === "tasks") return `#/tasks/${route.taskGroup}`;
  if (route.screen === "channels") return `#/channels/${route.channelTab}`;
  return "#/settings";
}
