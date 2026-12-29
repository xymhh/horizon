// 预览专用模拟数据层：只在构建时 NEXT_PUBLIC_MOCK=1 才启用（Cloudflare Pages 预览）。
// 生产构建不带这个开关，api() 仍走真实后端。数据全是编的，不连任何真实服务，
// 写操作只改内存里的副本，刷新即还原。
type Row = Record<string, any>;

const GB = 1024 ** 3;

function poster(title: string, hue: number, wide = false): string {
  const w = wide ? 960 : 400;
  const h = wide ? 540 : 600;
  const chars = [...title.replace(/[：:·\s]/g, "")];
  const lines: string[] = [];
  for (let i = 0; i < chars.length && lines.length < 4; i += wide ? 8 : 4) {
    lines.push(chars.slice(i, i + (wide ? 8 : 4)).join(""));
  }
  const font = wide ? 72 : 64;
  const text = lines
    .map((line, i) => `<text x="50%" y="${h / 2 + (i - (lines.length - 1) / 2) * (font + 14)}" font-size="${font}" fill="rgba(255,244,220,.92)" text-anchor="middle" font-family="sans-serif" font-weight="700">${line}</text>`)
    .join("");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="hsl(${hue},45%,26%)"/><stop offset="1" stop-color="hsl(${(hue + 60) % 360},55%,12%)"/></linearGradient></defs><rect width="100%" height="100%" fill="url(#g)"/><circle cx="${w * 0.82}" cy="${h * 0.16}" r="${w * 0.28}" fill="hsla(${hue},70%,65%,.25)"/>${text}<text x="50%" y="${h - 28}" font-size="20" fill="rgba(255,244,220,.55)" text-anchor="middle" font-family="sans-serif">预览模拟海报</text></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

const MOVIES: [string, number, number, string[], string][] = [
  ["沙丘2", 2024, 8.2, ["科幻", "冒险"], "US"], ["奥本海默", 2023, 8.1, ["剧情", "历史"], "US"],
  ["蜘蛛侠：纵横宇宙", 2023, 8.4, ["动画", "动作"], "US"], ["流浪地球2", 2023, 7.5, ["科幻", "冒险"], "CN"],
  ["满江红", 2023, 7.0, ["喜剧", "悬疑"], "CN"], ["封神第一部：朝歌风云", 2023, 7.2, ["动作", "奇幻"], "CN"],
  ["芭比", 2023, 7.0, ["喜剧", "奇幻"], "US"], ["疾速追杀4", 2023, 7.7, ["动作", "惊悚"], "US"],
  ["银河护卫队3", 2023, 7.9, ["科幻", "冒险"], "US"], ["灌篮高手", 2022, 8.3, ["动画", "剧情"], "JP"],
  ["铃芽之旅", 2022, 7.6, ["动画", "奇幻"], "JP"], ["阿凡达：水之道", 2022, 7.6, ["科幻", "冒险"], "US"],
  ["壮志凌云2：独行侠", 2022, 8.2, ["动作", "剧情"], "US"], ["新蝙蝠侠", 2022, 7.7, ["犯罪", "悬疑"], "US"],
  ["寄生虫", 2019, 8.5, ["剧情", "惊悚"], "KR"], ["小丑", 2019, 8.4, ["犯罪", "剧情"], "US"],
  ["复仇者联盟4：终局之战", 2019, 8.2, ["动作", "冒险"], "US"], ["千与千寻", 2001, 8.5, ["动画", "奇幻"], "JP"],
  ["肖申克的救赎", 1994, 9.3, ["剧情", "犯罪"], "US"], ["霸王别姬", 1993, 9.1, ["剧情", "爱情"], "CN"],
  ["这个杀手不太冷", 1994, 8.5, ["动作", "剧情"], "FR"], ["盗梦空间", 2010, 8.4, ["科幻", "动作"], "US"],
  ["星际穿越", 2014, 8.4, ["科幻", "冒险"], "US"], ["无间道", 2002, 8.1, ["犯罪", "剧情"], "CN"],
];
const SHOWS: [string, number, number, string[], string][] = [
  ["凡人修仙传", 2025, 8.6, ["动画", "奇幻"], "CN"], ["吞噬星空", 2020, 8.4, ["动画", "科幻"], "CN"],
  ["仙逆", 2023, 8.5, ["动画", "奇幻"], "CN"], ["新聊斋", 2025, 7.8, ["动画", "奇幻"], "CN"],
  ["隐瞒之事", 2025, 7.9, ["剧情", "悬疑"], "CN"], ["漫长的季节", 2023, 9.0, ["剧情", "犯罪"], "CN"],
  ["狂飙", 2023, 8.5, ["犯罪", "剧情"], "CN"], ["三体", 2023, 8.7, ["科幻", "剧情"], "CN"],
  ["繁花", 2023, 8.4, ["剧情"], "CN"], ["庆余年第二季", 2024, 8.3, ["剧情", "古装"], "CN"],
  ["绝命毒师", 2008, 9.5, ["犯罪", "剧情"], "US"], ["权力的游戏", 2011, 8.4, ["剧情", "奇幻"], "US"],
  ["最后生还者", 2023, 8.8, ["剧情", "科幻"], "US"], ["星期三", 2022, 8.5, ["喜剧", "奇幻"], "US"],
  ["鱿鱼游戏", 2021, 8.0, ["剧情", "惊悚"], "KR"], ["黑暗荣耀", 2022, 8.1, ["剧情", "悬疑"], "KR"],
  ["鬼灭之刃", 2019, 8.7, ["动画", "动作"], "JP"], ["进击的巨人", 2013, 9.1, ["动画", "剧情"], "JP"],
  ["咒术回战", 2020, 8.6, ["动画", "动作"], "JP"], ["间谍过家家", 2022, 8.5, ["动画", "喜剧"], "JP"],
  ["怪奇物语", 2016, 8.6, ["科幻", "悬疑"], "US"], ["黑镜", 2011, 8.7, ["科幻", "惊悚"], "GB"],
  ["神探夏洛克", 2010, 9.1, ["犯罪", "悬疑"], "GB"], ["请回答1988", 2015, 9.0, ["剧情", "喜剧"], "KR"],
];

function mediaItem(kind: "movie" | "tv", row: [string, number, number, string[], string], index: number): Row {
  const [title, year, rating, genres, region] = row;
  return {
    tmdb_id: (kind === "movie" ? 900000 : 800000) + index * 7 + 1,
    title, year, rating, genres, region,
    media_type: kind, media_label: kind === "tv" ? "剧集" : "电影",
    poster_url: poster(title, (index * 47 + (kind === "tv" ? 180 : 20)) % 360),
    overview: `《${title}》的模拟简介：这是预览环境里编造的剧情概要，只用来看详情页的排版、字号和间距，长度按真实简介的常见规模写，足够撑起两三行文字，方便判断换行和截断是否正常。`,
  };
}
const MOVIE_ITEMS = MOVIES.map((row, i) => mediaItem("movie", row, i));
const SHOW_ITEMS = SHOWS.map((row, i) => mediaItem("tv", row, i));
const ALL_ITEMS = [...SHOW_ITEMS, ...MOVIE_ITEMS];
const GENRES = ["动作", "冒险", "动画", "喜剧", "犯罪", "剧情", "奇幻", "历史", "悬疑", "科幻", "惊悚", "爱情", "古装"]
  .map((name, i) => ({ id: 100 + i, name }));

let subscriptions: Row[] = [SHOW_ITEMS[0], SHOW_ITEMS[2], SHOW_ITEMS[5], MOVIE_ITEMS[0], SHOW_ITEMS[7]]
  .map(item => ({ ...item }));
let settings: Row = {
  enable_channel_monitor: true, auto_transfer_enabled: true, tmdb_auto_match_enabled: true,
  monitor_channels: "quarkshare\nanime_4k_share\nmovie_channel_115\ntv_drama_daily",
  max_downloads: 5, max_uploads: 5, disk_reserve_gb: 20,
  cd2_upload_dir: "/CloudNAS/TTD/频道", proxy_url: "", dry_run: false,
  ai_identification_enabled: true, ai_api_base_url: "https://api.example.com/v1",
  ai_api_key: "", ai_api_key_configured: true, ai_model: "preview-model",
  ai_daily_request_budget: 300, ai_min_request_interval_seconds: 15, ai_batch_min_size: 5,
  ai_batch_initial_size: 10, ai_batch_max_size: 50, ai_batch_wait_seconds: 60,
  ai_batch_successes_to_grow: 3, ai_batch_grow_by: 10, ai_connect_timeout_seconds: 15,
  ai_read_timeout_seconds: 180, ai_max_retries: 2, ai_failure_threshold: 3,
};
let connections: Row = {
  emby_host: "http://embyserver:8096", emby_user_id: "", emby_api_key: "", emby_api_key_configured: true,
  tmdb_api_key: "", tmdb_api_key_configured: true, tmdb_api_base_url: "https://api.themoviedb.org/3",
  tmdb_image_base_url: "https://image.tmdb.org/t/p", tmdb_language: "zh-CN", tmdb_region: "CN",
};
let channelStatus: Row = {
  re0: { enabled: true, logged: true, account: "preview_user", points: 1280, level: "Lv.6" },
  dian115: { enabled: true, logged: true, account: "preview@example.com", points: 356 },
  hdhaven: { enabled: false, logged: false, account: "", points: null },
  gying: { enabled: true, logged: true, account: "preview_user", points: 88 },
};
let credentials: Row = {
  max_unlock_points: 0, re0_username: "preview_user", dian115_email: "preview@example.com",
  hdhaven_username: "", gying_username: "preview_user",
};
let ttdState: Row = { connected: false, base_url: "http://ttd:12366", username: "", synced: [] };

const CHANNELS: Row = {
  quarkshare: { title: "夸克资源分享频道", username: "quarkshare", messages_total: 18240 },
  anime_4k_share: { title: "动漫 4K 分享", username: "anime_4k_share", messages_total: 9630 },
  movie_channel_115: { title: "电影 115 分享站", username: "movie_channel_115", messages_total: 11208 },
  tv_drama_daily: { title: "电视剧每日更新", username: "tv_drama_daily", messages_total: 4734 },
};
const CHANNEL_IDS = Object.keys(CHANNELS);

function minutesAgo(minutes: number): string {
  return new Date(Date.now() - minutes * 60000).toISOString();
}

function channelMessages(tab: string, status: string, query: string): Row[] {
  const rows: Row[] = [];
  for (let i = 0; i < 20; i++) {
    const item = ALL_ITEMS[(i * 3 + tab.length) % ALL_ITEMS.length];
    const channelId = CHANNEL_IDS[i % CHANNEL_IDS.length];
    const episode = 180 - i;
    const raw = `${item.title} ${item.year} 第${episode}集 2160p WEB-DL H265 AAC 国语中字 夸克网盘分享 更新至最新集 完整合集打包`;
    const base: Row = {
      channel_id: channelId, channel_title: CHANNELS[channelId].title,
      message_id: 500000 - i * 13, id: 500000 - i * 13,
      title: raw, text: `${raw}\n链接见下方，提取码已附。预览模拟消息，不含真实分享链接。`,
      date: minutesAgo(12 + i * 47), link: "https://pan.quark.cn/s/preview-mock",
      poster_url: item.poster_url,
    };
    if (tab === "unmatched") {
      const kind = status !== "all" ? status : ["needs_confirmation", "failed", "other"][i % 3];
      if (kind === "needs_confirmation") {
        rows.push({ ...base, match_status: "needs_confirmation", match_reason: "同名多版本，年份对不上",
          match_candidates: [item, ALL_ITEMS[(i * 3 + 5) % ALL_ITEMS.length]].map(c => ({
            tmdb_id: c.tmdb_id, title: c.title, year: c.year, media_type: c.media_type,
            media_label: c.media_label, poster_url: c.poster_url, rating: c.rating, episode_count: 24,
          })) });
      } else if (kind === "failed") {
        rows.push({ ...base, match_status: "failed", match_reason: "TMDB 请求超时" });
      } else {
        rows.push({ ...base, match_status: "unmatched", match_reason: "标题没对上 TMDB 条目" });
      }
    } else {
      rows.push({ ...base, tmdb_id: item.tmdb_id, matched_title: item.title, matched_year: item.year,
        media_type: item.media_type, subscribed: subscriptions.some(s => s.tmdb_id === item.tmdb_id),
        task_state: tab === "processed" ? (i % 5 === 4 ? "failed" : "done") : i % 4 === 0 ? "queued" : "" });
    }
  }
  return query ? rows.filter(r => String(r.title).includes(query) || String(r.matched_title || "").includes(query)) : rows;
}

function taskRows(group: string): Row[] {
  const show = (i: number) => SHOW_ITEMS[i % SHOW_ITEMS.length];
  if (group === "download") {
    return [
      ...[0, 1, 2].map(i => ({
        id: `dl-${i}`, task_id: `dl-${i}`, gopeed_task_id: `gp-${i}`,
        title: show(i).title, year: show(i).year, poster_url: show(i).poster_url,
        season: 1, episode: 206 - i, status: "downloading", _source: "夸克",
        total_size: 2.4 * GB, downloaded: (0.9 + i * 0.6) * GB, speed: (6.5 - i * 1.8) * 1024 ** 2,
      })),
      { id: "dl-wait", task_id: "dl-wait", title: show(4).title, year: show(4).year,
        poster_url: show(4).poster_url, season: 1, episode: 17, status: "pending_download",
        stage: "compare", wait_reason: "同集多版本比较中，待比较池满 5 分钟后只下最大版本",
        wait_until: new Date(Date.now() + 3 * 60000).toISOString(), total_size: 1.8 * GB },
      { _unit: "group", key: "grp-1", id: "grp-1", title: show(1).title, year: show(1).year,
        poster_url: show(1).poster_url, count: 12, total_size: 26 * GB,
        items: Array.from({ length: 12 }, (_, i) => ({ id: `g1-${i}`, task_id: `g1-${i}`, season: 1, episode: 244 + i })) },
    ];
  }
  if (group === "upload") {
    return [
      ...[0, 3].map((s, i) => ({
        id: `up-${i}`, task_id: `up-${i}`, title: show(s).title, year: show(s).year,
        poster_url: show(s).poster_url, season: 1, episode: 205 - i, status: "uploading",
        _source: "CD2", total_size: 2.4 * GB, transferred: (1.5 - i * 0.7) * GB,
        speed: (3.2 - i) * 1024 ** 2,
      })),
      { id: "up-wait", task_id: "up-wait", title: show(2).title, year: show(2).year,
        poster_url: show(2).poster_url, season: 1, episode: 173, status: "pending_upload",
        stage: "cd2_copy", total_size: 2.1 * GB },
    ];
  }
  return [
    { id: "f-1", task_id: "f-1", title: show(6).title, year: show(6).year, poster_url: show(6).poster_url,
      season: 1, episode: 39, status: "failed", _source: "夸克",
      error: "分享已失效：夸克链接返回 410，文件已被删除" },
    { id: "f-2", task_id: "f-2", title: show(9).title, year: show(9).year, poster_url: show(9).poster_url,
      season: 2, episode: 12, status: "failed", _source: "CD2",
      error: "上传中断：115 OSS 连接被重置，重试 3 次仍失败" },
    { id: "f-3", task_id: "f-3", title: MOVIE_ITEMS[3].title, year: MOVIE_ITEMS[3].year,
      poster_url: MOVIE_ITEMS[3].poster_url, status: "failed", _source: "夸克",
      error: "磁盘剩余低于预留 20 GB，已暂停下载" },
  ];
}

function resourcesFor(source: string, title: string): Row[] {
  const specs: Record<string, [number, string, number | null][]> = {
    telegram: [[8, "夸克", null], [6, "夸克", null], [4, "夸克", null]],
    Re0: [[5, "115", 0], [3, "115", 30], [2, "115", 50]],
    dian115: [[4, "115", 0], [2, "115", 20]],
    gying: [[6, "夸克", null], [4, "115", null], [2, "夸克", null]],
  };
  const [count, pan, points] = (specs[source] || specs.telegram)[0];
  return Array.from({ length: count }, (_, i) => ({
    id: `${source}-${i}`, source, channel_id: CHANNEL_IDS[i % CHANNEL_IDS.length],
    channel_title: source === "telegram" ? CHANNELS[CHANNEL_IDS[i % CHANNEL_IDS.length]].title : source,
    message_id: 600000 - i * 7,
    title: `${title} ${i % 2 ? "1080p" : "2160p"} ${i % 3 ? "WEB-DL H265" : "BluRay REMUX"} 国语中字${i === 0 ? " 完整合集 超长标题用来测试列表截断和换行是否正常" : ""}`,
    episode_range: i === 0 ? "全集" : `E01–E${24 - i * 2}`,
    size: Math.round((18 - i * 3.4) * GB), provider: pan, pan_type: pan === "夸克" ? "quark" : "115",
    points: points === null ? undefined : i === 0 ? 0 : points, unlocked: i === 0,
    date: minutesAgo(90 + i * 600),
    share_url: pan === "夸克" ? "https://pan.quark.cn/s/preview-mock" : "https://115.com/s/preview-mock",
    resolution_tags: [i % 2 ? "1080p" : "2160p"], subtitle_languages: ["简体中文"],
  }));
}

function detailFor(mediaType: string, tmdbId: number): Row {
  const item = ALL_ITEMS.find(x => x.tmdb_id === tmdbId) ||
    { ...SHOW_ITEMS[0], tmdb_id: tmdbId, media_type: mediaType };
  const isTv = mediaType === "tv";
  return {
    ...item, media_type: mediaType,
    backdrop_url: poster(item.title, 210, true),
    original_title: item.title, tagline: "预览模拟标语",
    release_date: `${item.year}-03-15`, status: isTv ? "Returning Series" : "Released",
    runtime: isTv ? 24 : 128, countries: ["中国"], vote_count: 12840,
    number_of_seasons: isTv ? 2 : undefined, number_of_episodes: isTv ? 48 : undefined,
    seasons: isTv ? [{ season_number: 1, episode_count: 24 }, { season_number: 2, episode_count: 24 }] : [],
    cast: ["张三", "李四", "王五", "赵六", "钱七", "孙八"].map((name, i) => ({ name, character: `角色${i + 1}` })),
    crew: [{ name: "导演甲", job: "Director" }, { name: "编剧乙", job: "Writer" }],
    recommendations: ALL_ITEMS.filter(x => x.media_type === mediaType && x.tmdb_id !== tmdbId).slice(0, 8),
  };
}

export async function mockApi(path: string, init?: RequestInit): Promise<any> {
  await new Promise(resolve => setTimeout(resolve, 60));
  const url = new URL(path, "http://preview.local");
  const p = url.pathname;
  const method = (init?.method || "GET").toUpperCase();
  const body: Row = (() => { try { return JSON.parse(String(init?.body || "{}")); } catch { return {}; } })();
  const q = url.searchParams;

  if (p === "/session") return { authenticated: true };
  if (p === "/login" || p === "/logout") return { ok: true };
  if (p === "/admin-auth") return method === "PUT" ? { username: body.username || "preview" } : { username: "preview" };

  if (p === "/subscriptions") {
    if (method === "POST") {
      if (body.tmdb_id && !subscriptions.some(s => s.tmdb_id === body.tmdb_id)) subscriptions = [{ ...body }, ...subscriptions];
      return { ok: true };
    }
    if (method === "DELETE") { subscriptions = subscriptions.filter(s => s.tmdb_id !== body.tmdb_id); return { ok: true }; }
    return { items: subscriptions };
  }

  if (p === "/discover/genres") return { items: GENRES };
  if (p === "/discover" || p === "/discover/search") {
    const mediaType = q.get("media_type") || "movie";
    let items = mediaType === "tv" ? SHOW_ITEMS : mediaType === "movie" ? MOVIE_ITEMS : ALL_ITEMS;
    const query = (q.get("q") || "").trim();
    if (query) items = items.filter(x => x.title.includes(query));
    const genre = GENRES.find(g => String(g.id) === q.get("genre"))?.name;
    if (genre) items = items.filter(x => x.genres.includes(genre));
    if (q.get("region")) items = items.filter(x => x.region === q.get("region"));
    if (q.get("year")) items = items.filter(x => String(x.year) === q.get("year"));
    if (q.get("sort_by") === "vote_average.desc") items = [...items].sort((a, b) => b.rating - a.rating);
    return { items, total: items.length };
  }
  if (p === "/media-resources/search") {
    const query = (q.get("q") || "").trim();
    const matched = ALL_ITEMS.filter(x => !query || x.title.includes(query)).slice(0, 6);
    return { items: matched.map((item, i) => ({
      tmdb_id: item.tmdb_id, title: item.title, year: item.year, poster_url: item.poster_url,
      share_count: 23 - i * 3, latest_time: minutesAgo(30 + i * 180),
      channels: CHANNEL_IDS.slice(0, 2 + (i % 3)), items: resourcesFor("telegram", item.title).slice(0, 3),
    })) };
  }
  const mediaMatch = p.match(/^\/media\/(movie|tv)\/(\d+)$/);
  if (mediaMatch) return detailFor(mediaMatch[1], Number(mediaMatch[2]));
  if (p === "/calendar") {
    const start = new Date(); const iso = (d: Date) => d.toISOString().slice(0, 10);
    return { start: iso(start), items: Array.from({ length: 28 }, (_, i) => {
      const item = SHOW_ITEMS[i % SHOW_ITEMS.length];
      const date = new Date(start); date.setDate(date.getDate() + (i % 14));
      return { ...item, air_date: iso(date), season_number: 1, episode_number: 200 + i, episode_name: `第${200 + i}集` };
    }) };
  }
  if (p === "/rankings") {
    const view = (id: string, label: string, items: Row[]) => ({ id, label, items });
    return { sources: [
      { id: "tmdb", label: "TMDB", views: [view("hot", "热门", ALL_ITEMS.slice(0, 18)), view("top", "高分", [...ALL_ITEMS].sort((a, b) => b.rating - a.rating).slice(0, 18))] },
      { id: "douban", label: "豆瓣", views: [view("tv", "剧集榜", SHOW_ITEMS.slice(0, 18)), view("movie", "电影榜", MOVIE_ITEMS.slice(0, 18))] },
    ] };
  }
  const missingMatch = p.match(/^\/emby\/missing\/(movie|tv)\/(\d+)$/);
  if (missingMatch) {
    const isTv = missingMatch[1] === "tv";
    const missingCount = isTv ? Number(missingMatch[2]) % 5 : 0;
    return { configured: true, matched: !isTv, count: missingCount,
      missing: Array.from({ length: missingCount }, (_, i) => ({ season: 1, episode: 206 - i })),
      present: isTv ? Array.from({ length: 24 - missingCount }, (_, i) => ({ season: 1, episode: i + 1 })) : [] };
  }
  if (/^\/media-resources\/\d+$/.test(p)) return { items: resourcesFor("telegram", "预览剧集") };
  if (p === "/re0/resources/search") return { items: resourcesFor("Re0", body.title || "预览剧集") };
  if (p === "/sites/resources/search") return { items: resourcesFor(body.site || "gying", body.title || "预览剧集") };
  if (p.endsWith("/resources/transfer")) return { ok: true, result: { message: "预览：已假装提交转存" } };

  if (p === "/channels") return CHANNELS;
  if (p === "/channel-messages") {
    const tab = q.get("tab") || "matched";
    const items = channelMessages(tab, q.get("status") || "all", (q.get("q") || "").trim());
    const totals: Row = { matched: 29492, transferable: 128, processed: 420, unmatched: 6392 };
    return { items, total: totals[tab] || items.length, pages: Math.ceil((totals[tab] || items.length) / 20),
      counts: { ...totals, unmatched_needs_confirmation: 3735, unmatched_failed: 2630, unmatched_other: 27 },
      overview: { monitoring: true, interval_seconds: 300, last_check_at: minutesAgo(4) },
      sync: { stored_count: 43812, backfill_complete: true } };
  }
  if (p === "/channel-identification") {
    return { status: "completed", total: 6392, completed: 6392, matched: 1820,
      needs_confirmation: 3735, failed: 610, filtered: 227, ai_waiting: 0, last_error: "",
      ai_usage: { budget: 300, remaining: 214, requests: 86, identified_titles: 182,
        cache_hits: 1240, batch_size: 50, last_batch: 50, active: 0, pending_titles: 0 } };
  }
  if (p === "/channel-actions") return { status: "queued", message: "预览：已假装加入队列", request_id: "preview-1" };
  if (p.startsWith("/channel-transfers/")) return { status: "queued" };
  if (p === "/channel-monitor/check") return { message: "预览：已假装开始检查频道" };

  if (p === "/tasks") {
    const group = q.get("group") || "download";
    const items = taskRows(group);
    return { items, total: items.length, pages: 1, page: 1,
      counts: { download: 17, upload: 5, failed: 3 },
      summary: { downloading: 3, uploading: 2, download_speed: 14.2 * 1024 ** 2,
        upload_speed: 5.4 * 1024 ** 2, disk_free: 77 * GB, disk_total: 200 * GB } };
  }
  if (p === "/task-actions") return { affected: (body.ids || []).length || 1, failures: [] };

  if (p === "/settings") {
    if (method === "PUT") { settings = { ...settings, ...body, ai_api_key: "" }; return settings; }
    return settings;
  }
  if (p === "/settings/ai-test") return { message: "预览：AI 接口假装连接成功" };
  if (p === "/cd2/token") return method === "DELETE" ? { configured: false } : { configured: true, connected: true };
  if (p === "/cd2/test") return { ok: true };
  if (p === "/integrations") return {
    tg_logged: true, transfer_115_configured: true, emby_configured: true,
    tmdb_configured: true, gopeed_configured: true,
    cloud_logins: { Re0: true, dian115: true, hdhaven: false, gying: true },
    channel_enabled: Object.fromEntries(Object.entries(channelStatus).map(([k, v]: [string, Row]) => [k, v.enabled !== false])),
  };
  if (p === "/channels/credentials") {
    if (method === "PUT") credentials = { ...credentials, ...body };
    return credentials;
  }
  if (p === "/channels/status") return channelStatus;
  const siteMatch = p.match(/^\/channels\/(\w+)\/(login|enabled)$/);
  if (siteMatch) {
    const [, site, action] = siteMatch;
    if (action === "enabled") channelStatus = { ...channelStatus, [site]: { ...channelStatus[site], enabled: !!body.enabled } };
    if (action === "login" && method === "POST") channelStatus = { ...channelStatus, [site]: { ...channelStatus[site], logged: true, account: "preview_user" } };
    if (action === "login" && method === "DELETE") channelStatus = { ...channelStatus, [site]: { ...channelStatus[site], logged: false } };
    return { ok: true, account: "preview_user" };
  }
  if (p === "/connections") {
    if (method === "PUT") connections = { ...connections, ...body, emby_api_key: "", tmdb_api_key: "" };
    return connections;
  }
  if (p === "/connections/test") return { ok: true };
  if (p === "/ttd") {
    if (method === "DELETE") ttdState = { connected: false, base_url: "http://ttd:12366", username: "", synced: [] };
    return ttdState;
  }
  if (p === "/ttd/connect" || p === "/ttd/sync") {
    ttdState = { connected: true, base_url: body.base_url || "http://ttd:12366",
      username: body.username || "preview", synced: ["TMDB", "Emby", "115 Cookie", "TG API"],
      last_sync_at: new Date().toISOString() };
    return ttdState;
  }
  if (p === "/115/qrcode/start") return { image: poster("115 扫码", 150), uid: "preview", time: "0", sign: "preview" };
  if (p === "/115/qrcode/status") return { logged: false, status: 0 };
  if (p === "/tg/login/start" || p === "/tg/login/verify") return { ok: true };

  // 其余写操作一律假装成功，预览里点什么都不会真动生产。
  return { ok: true };
}
