import { readFileSync } from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DetailPage from "../DetailPage";
import { ChannelMessageCard } from "../components/ChannelMessageCard";

const app = readFileSync(new URL("../App.tsx", import.meta.url), "utf8");
const detailSource = readFileSync(new URL("../DetailPage.tsx", import.meta.url), "utf8");
const styles = readFileSync(new URL("../../app/globals.css", import.meta.url), "utf8");

const detailHtml = renderToStaticMarkup(createElement(DetailPage, {
  detail: {
    tmdb_id: 12, media_type: "tv", title: "North Harbor", original_title: "North Harbor",
    year: 2024, rating: 8.2, poster_url: "/poster.jpg", overview: "A coastal mystery.",
    genres: [{ name: "Drama" }], seasons: [{ season_number: 1, episode_count: 2 }], number_of_episodes: 2,
  },
  missing: { configured: true, missing: [{ season: 1, episode: 2 }], present: [{ season: 1, episode: 1 }] },
  resources: [{ id: 7, title: "North Harbor S01", source: "Telegram", channel_title: "Harbor TV", share_url: "https://pan.quark.cn/s/abc" }],
  subscribed: false, busy: false, resourcesLoading: false, re0Connected: false, re0Error: "",
  siteConnected: {}, siteErrors: {}, transferStates: {}, isSubscribedItem: () => false,
  onBack: () => {}, onToggleSubscription: () => {}, onRefreshResources: () => {},
  onTransfer: () => {}, onOpenRelated: () => {}, onGoTasks: () => {},
}));
const channelCardHtml = renderToStaticMarkup(createElement(ChannelMessageCard, {
  item: { id: 5, title: "North Harbor", match_status: "needs_confirmation", poster_url: "" },
  title: "North Harbor (2024)", rawTitle: "North.Harbor.S01", channelTime: "Harbor TV · 2026/12/28",
  badgeLabel: "待确认", badgeKind: "warn", subscribed: true, onOpen: () => {},
}));

describe("primary screen structure", () => {
  it("keeps discovery hero, prominent search, filters, poster wall and channel sync summary", () => {
    for (const marker of ["explore-heading", "explore-search", "discovery-feature", "filter-panel", "poster-wall-heading", "channel-sync-card"]) expect(app).toContain(marker);
    expect(app).toContain('aria-label="搜索电影或剧集"');
    expect(app).toContain('aria-label="影视筛选"');
    expect(app).toContain("openDetail(items[0])");
  });

  it("renders channel cards with an actual action column and keeps its callback connected", () => {
    expect(channelCardHtml).toContain('class="message-row needs-confirmation"');
    expect(channelCardHtml).toContain("North Harbor (2024)");
    expect(channelCardHtml).toContain('class="message-card-main"');
    expect(channelCardHtml).toContain('aria-label="打开频道消息操作：North Harbor (2024)"');
    expect(channelCardHtml).toContain('class="message-side"');
    expect(channelCardHtml).toContain('class="message-open-action"');
    expect(channelCardHtml).toContain("查看操作");
    expect(app).toContain("<ChannelMessageCard key={key}");
    expect(app).toContain("onOpen={open}");
    expect(styles).toContain(".message-card-main{display:grid;");
    expect(app).toContain('aria-label="频道消息筛选"');
    expect(app).toContain('aria-label="未匹配状态筛选"');
  });

  it("keeps task groups, live speeds, disk status, pagination and queue actions", () => {
    expect(app).toContain('aria-label="任务与磁盘总览"');
    expect(app).toContain("task-overview-heading");
    expect(app).toContain("task-group-label");
    expect(app).toContain('aria-label="任务分组"');
    expect(app).toContain("renderTaskRows(taskRows");
    expect(app).toContain('runTaskAction(allPaused?"continue_all":"pause_all")');
    expect(app).toContain('onClick={()=>setTaskPage(x=>x+1)}');
  });

  it("provides responsive settings groups and preserves save and secret handling", () => {
    expect(app).toContain('className="settings-overview"');
    expect(app).toContain('className="settings-layout"');
    expect(app).toContain('className="settings-nav" aria-label="设置分组"');
    expect(app).toContain('className="settings-panel"');
    expect(app).toContain("onSubmit={saveSettings}");
    expect(app).toContain("已配置，密钥不会回显");
    expect(app).toContain('className="settings-save"');
  });

  it("renders detail into distinct primary and inventory columns with live resource controls", () => {
    expect(detailHtml).toContain('class="d-detail-layout"');
    expect(detailHtml).toContain('class="d-primary-column"');
    expect(detailHtml).toContain('class="d-detail-sidebar" aria-label="入库状态与影视信息"');
    expect(detailHtml).toContain('class="d-card d-status"');
    expect(detailHtml).toContain('class="d-ep miss"');
    expect(detailHtml).toContain('class="d-info-row"');
    expect(detailHtml).toContain('aria-label="资源渠道"');
    expect(detailHtml).toContain('aria-label="网盘类型"');
    expect(detailHtml).toContain('aria-label="资源成本"');
    expect(detailHtml).toContain('class="d-res-row"');
    expect(detailSource).toContain("props.onTransfer(resource)");
    expect(detailSource).toContain("props.onToggleSubscription");
  });

  it("defines desktop and mobile structure rules for both cards and detail columns", () => {
    expect(styles).toMatch(/\.message-row\{display:grid;grid-template-columns:minmax\(0,1fr\) 112px/);
    expect(styles).toMatch(/\.message-card-main\{display:grid;grid-template-columns:54px minmax\(0,1fr\)/);
    expect(styles).toMatch(/\.message-row\{grid-template-columns:minmax\(0,1fr\) 78px/);
    expect(styles).toMatch(/\.message-card-main\{grid-template-columns:40px minmax\(0,1fr\)/);
    expect(styles).toContain(".message-side{display:flex;flex-direction:column");
    expect(styles).toContain(".d-detail-layout{display:grid;grid-template-columns:minmax(0,1fr) 356px");
    expect(styles).toContain(".d-detail-layout{grid-template-columns:minmax(0,1fr);gap:10px}");
    expect(styles).toContain(".d-detail-sidebar{display:contents}");
    expect(styles).toContain(".d-detail-sidebar .d-status{order:1;");
    expect(styles).toContain(".d-primary-column{order:2;grid-column:1/-1;gap:10px}");
  });
});
