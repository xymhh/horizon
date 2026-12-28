import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const app = readFileSync(new URL("../App.tsx", import.meta.url), "utf8");
const detail = readFileSync(new URL("../DetailPage.tsx", import.meta.url), "utf8");
const styles = readFileSync(new URL("../index.css", import.meta.url), "utf8");

describe("primary screen structure", () => {
  it("keeps discovery hero, prominent search, filters, poster wall and channel sync summary", () => {
    for (const marker of ["explore-heading", "explore-search", "discovery-feature", "filter-panel", "poster-wall-heading", "channel-sync-card"]) {
      expect(app).toContain(marker);
    }
    expect(app).toContain('aria-label="搜索电影或剧集"');
    expect(app).toContain('aria-label="影视筛选"');
    expect(app).toContain("openDetail(items[0])");
    expect(app).toContain("channel-messages?channel_id=all&tab=matched&page=1&page_size=1");
    expect(app).toContain('onClick={() => setScreen("channels")}');
  });

  it("gives channels, tasks, settings and details their own page hierarchy", () => {
    expect(app.match(/className="section-page-heading"/g)).toHaveLength(3);
    expect(app).toContain('className="tasks-screen"');
    expect(app).toMatch(/className="[^"]*settings-screen/);
    expect(detail).toContain("d-hero");
    expect(styles).toContain(".section-page-heading");
    expect(styles).toContain("@media(max-width:760px)");
  });
});
