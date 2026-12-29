import { useMemo, useState } from "react";
import {
  ChevronLeft, CircleDot, ExternalLink, Clock, FileVideo, Film, Globe, HardDrive, Heart, Layers, LoaderCircle, MonitorPlay, Play, RefreshCw, Star,
} from "lucide-react";
import { Button } from "@/components/ui/button";

export type Row = Record<string, any>;

const CHANNELS = ["Telegram", "Re0", "dian115", "hdhaven", "gying"] as const;
type Channel = (typeof CHANNELS)[number];

function resourceChannel(resource: Row): Channel {
  const source = String(resource.source || resource.source_name || resource.channel_type || resource.link_type || "").toLowerCase();
  if (source.includes("dian115")) return "dian115";
  if (source.includes("hdhaven")) return "hdhaven";
  if (source.includes("gying")) return "gying";
  if (source.includes("re0") || source.includes("hdhive")) return "Re0";
  return "Telegram";
}
function sizeText(value: unknown) {
  const n = Number(value || 0);
  if (!n) return "";
  if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(1)} GB`;
  if (n >= 1024 ** 2) return `${(n / 1024 ** 2).toFixed(0)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${n} B`;
}
function pointsOf(resource: Row): number | null {
  const raw = resource.points ?? resource.cost_points;
  if (raw === null || raw === undefined || raw === "") return null;
  const n = Number(raw);
  return Number.isFinite(n) ? Math.max(0, n) : null;
}
function providerOf(resource: Row): "115" | "夸克" {
  const provider = String(resource.provider || "").trim();
  if (provider === "夸克" || provider === "115") return provider;
  const pan = String(resource.pan_type || "").trim();
  if (["quark", "夸克", "夸克网盘"].includes(pan)) return "夸克";
  const url = String(resource.share_url || resource.link || "");
  if (url.includes("pan.quark.cn/s/")) return "夸克";
  if (resourceChannel(resource) === "Telegram" && resource.link_type === "quark") return "夸克";
  return "115";
}
function isFree(resource: Row) {
  const points = pointsOf(resource);
  return points === null || points === 0 || !!resource.unlocked;
}

function tagList(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(v => String(v).trim()).filter(Boolean);
  const text = String(value || "").trim();
  return text ? [text] : [];
}
function dateText(value: unknown) {
  const text = String(value || "").trim();
  const m = text.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})/);
  return m ? `${m[1]}/${m[2].padStart(2, "0")}/${m[3].padStart(2, "0")}` : text;
}
function transferStateKey(resource: Row) {
  // Must match the keys App.tsx writes into transferStates.
  const channel = resourceChannel(resource);
  if (channel !== "Telegram") {
    return `${channel}:${resource.id || resource.candidate_item_id || resource.slug || resource.share_url}`;
  }
  return `${resource.channel_id}:${resource.message_id || resource.id}`;
}

function resourceLink(resource: Row): { href: string; label: string } {
  const share = String(resource.share_url || resource.link || "").trim();
  const supported = /pan\.quark\.cn\/s\/|115\.com\/s\/|115cdn\.com\/s\/|anxia\.com\/s\//.test(share);
  const locked = pointsOf(resource) !== null && Number(pointsOf(resource)) > 0 && !resource.unlocked;
  if (supported && !locked) return { href: share, label: `打开${providerOf(resource)}分享，确认里面的文件` };
  const page = String(resource.page_url || "").trim();
  if (/^https?:\/\//.test(page)) return { href: page, label: "打开资源站页面解锁" };
  return { href: "", label: "" };
}
function quarkShareUrl(resource: Row): string {
  const raw = String(resource.link || resource.share_url || "").trim();
  if (!/^https:\/\/pan\.quark\.cn\/s\//.test(raw)) return "";
  const code = String(resource.extract_code || "").trim();
  if (code && !/[?&]pwd=/.test(raw)) return `${raw}${raw.includes("?") ? "&" : "?"}pwd=${encodeURIComponent(code)}`;
  return raw;
}
function epLabel(season: number, episode: number, multiSeason: boolean) {
  return multiSeason ? `S${String(season).padStart(2, "0")}E${episode}` : `E${episode}`;
}
const STATUS_LABEL: Record<string, string> = {
  "Returning Series": "连载中", "Ended": "已完结", "Canceled": "已取消",
  "In Production": "制作中", "Planned": "计划中", "Pilot": "试播",
  "Released": "已上映", "Post Production": "后期制作", "Rumored": "传闻",
};

export interface DetailPageProps {
  detail: Row;
  missing: Row | null;
  resources: Row[];
  subscribed: boolean;
  busy: boolean;
  resourcesLoading: boolean;
  re0Connected: boolean;
  re0Error: string;
  siteConnected: Record<string, boolean>;
  channelEnabled?: Record<string, boolean>;
  siteErrors: Record<string, string>;
  transferStates: Record<string, string>;
  isSubscribedItem: (item: Row) => boolean;
  onBack: () => void;
  onToggleSubscription: () => void;
  onRefreshResources: () => void;
  onTransfer: (resource: Row) => void;
  onOpenRelated: (item: Row) => void;
  onGoTasks: () => void;
}

export default function DetailPage(props: DetailPageProps) {
  const { detail, missing, resources, subscribed } = props;
  const [channelFilter, setChannelFilter] = useState<"全部" | Channel>("全部");
  const [costFilter, setCostFilter] = useState<"全部" | "免费" | "需积分">("全部");
  const [panFilter, setPanFilter] = useState<"全部网盘" | "115" | "夸克">("全部网盘");
  const [visibleCount, setVisibleCount] = useState(10);
  const [seasonTab, setSeasonTab] = useState<number | null>(null);
  const [epsExpanded, setEpsExpanded] = useState(false);

  const isTv = detail.media_type === "tv";
  const genres: string[] = (Array.isArray(detail.genres) ? detail.genres : [])
    .map((g: Row) => String(g?.name || g || "").trim()).filter(Boolean);
  const originalTitle = String(detail.original_title || "").trim();
  const showOriginal = originalTitle && originalTitle !== detail.title;

  const missingList: { season: number; episode: number }[] = Array.isArray(missing?.missing) ? missing.missing : [];
  const presentList: { season: number; episode: number }[] = Array.isArray(missing?.present) ? missing.present : [];
  const embyKnown = !!missing && !!missing.configured && !missing.error;
  const haveCount = presentList.length;
  const missingCount = missingList.length;
  const airedTotal = haveCount + missingCount;
  const pct = !embyKnown ? 0
    : !isTv ? (missing?.matched ? 100 : 0)
    : airedTotal > 0 ? Math.round((haveCount / airedTotal) * 100) : 0;
  const inEmby = embyKnown && (isTv ? haveCount > 0 : !!missing?.matched);

  const seasons = useMemo(() => (Array.isArray(detail.seasons) ? detail.seasons : [])
    .filter((s: Row) => Number(s.season_number) > 0 && Number(s.episode_count) > 0)
    .map((s: Row) => ({ season: Number(s.season_number), count: Number(s.episode_count) })), [detail.seasons]);
  const totalEpisodes = seasons.reduce((sum, s) => sum + s.count, 0);
  const multiSeason = seasons.length > 1;

  const channelStats = useMemo(() => CHANNELS.map(name => {
    const rows = resources.filter(r => resourceChannel(r) === name);
    return { name, total: rows.length, free: rows.filter(isFree).length, paid: rows.filter(r => !isFree(r)).length };
  }), [resources]);
  const visibleResources = resources.filter(r =>
    (channelFilter === "全部" || resourceChannel(r) === channelFilter) &&
    (panFilter === "全部网盘" || providerOf(r) === panFilter) &&
    (costFilter === "全部" || (costFilter === "免费" ? isFree(r) : !isFree(r))));
  const channelScoped = resources.filter(r => channelFilter === "全部" || resourceChannel(r) === channelFilter);
  const pan115Total = channelScoped.filter(r => providerOf(r) === "115").length;
  const costScoped = channelScoped.filter(r => panFilter === "全部网盘" || providerOf(r) === panFilter);
  const freeScoped = costScoped.filter(isFree).length;
  const freeTotal = resources.filter(isFree).length;

  const cast: Row[] = Array.isArray(detail.cast) ? detail.cast : [];
  const crew: Row[] = Array.isArray(detail.crew) ? detail.crew : [];
  const people: Row[] = [...crew.map(p => ({ ...p, role: p.job === "Director" ? "导演" : p.job || "" })),
    ...cast.map(p => ({ ...p, role: p.character ? `饰 ${p.character}` : "" }))];
  const related: Row[] = (Array.isArray(detail.recommendations) ? detail.recommendations : [])
    .filter((item: Row) => Number(item.tmdb_id) !== Number(detail.tmdb_id));

  const infoRows: [string, string][] = [];
  if (genres.length) infoRows.push(["类型", genres.join(" / ")]);
  infoRows.push(["分类", isTv ? "剧集" : "电影"]);
  if (detail.year) infoRows.push(["年份", String(detail.year)]);
  if (detail.release_date) infoRows.push([isTv ? "首播" : "上映", String(detail.release_date)]);
  if (detail.tmdb_id) infoRows.push(["TMDB", `编号 ${detail.tmdb_id}`]);
  if (detail.status) infoRows.push(["更新状态", STATUS_LABEL[String(detail.status)] || String(detail.status)]);
  if (isTv && detail.number_of_seasons) infoRows.push(["季数", `${detail.number_of_seasons} 季`]);
  if (isTv && (detail.number_of_episodes || totalEpisodes)) {
    infoRows.push(["总集数", `${detail.number_of_episodes || totalEpisodes} 集`]);
  }
  if (detail.runtime) infoRows.push([isTv ? "单集时长" : "片长", `${detail.runtime} 分钟`]);
  if (Array.isArray(detail.countries) && detail.countries.length) infoRows.push(["产地", detail.countries.join(" / ")]);
  if (Number(detail.vote_count) > 0) infoRows.push(["评分票数", Number(detail.vote_count).toLocaleString()]);
  infoRows.push(["订阅", subscribed ? "已订阅" : "未订阅"]);
  infoRows.push(["入库", !embyKnown ? "无法确认"
    : !isTv ? (missing?.matched ? "已入库" : "未入库")
    : airedTotal > 0 ? `已落盘 ${haveCount} / ${airedTotal} 集` : "未入库"]);

  const statusBadge = !embyKnown ? <span className="d-badge">状态未知</span>
    : isTv && missingCount > 0 ? <span className="d-badge red">缺 {missingCount} 集</span>
    : inEmby ? <span className="d-badge green">{isTv ? "已补齐" : "已入库"}</span>
    : <span className="d-badge">未入库</span>;

  const statusBig = !embyKnown ? <>Emby 状态无法确认</>
    : !isTv ? (missing?.matched ? <>全片 <small>已入库</small></> : <>Emby 还没有</>)
    : airedTotal > 0 ? <>{haveCount} / {airedTotal} 集 <small>已落盘</small></>
    : <>Emby 还没有</>;

  const statusNote = !embyKnown
    ? "Emby 缺集检测暂不可用，下面资源照常可以转存。"
    : isTv && missingCount > 0
      ? subscribed
        ? `已订阅，频道匹配上 TMDB ${detail.tmdb_id} 就自动补这 ${missingCount} 集。`
        : "还没订阅。订阅后频道出新集自动补；也可以在下面资源里手动转。"
      : inEmby
        ? isTv
          ? subscribed ? "Emby 已补齐，有新集会自动检查并补上。" : "Emby 已补齐。订阅后有新集会自动补。"
          : "Emby 里已经有这部，可以直接看。"
        : subscribed
          ? "已订阅，频道匹配上编号就自动转存入库。"
          : "订阅后按 TMDB 编号追更，频道匹配上才自动转；也可以先在下面手动转一份。";

  return <section className="detail-page" aria-label={`${detail.title || "影视"}详情`}>
    <div className="d-hero">
      {detail.backdrop_url
        ? <img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} className="d-backdrop" src={detail.backdrop_url} alt="" />
        : detail.poster_url && <img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} className="d-backdrop" src={detail.poster_url} alt="" />}
      <div className="d-hero-shade" />
      <button type="button" className="d-back" onClick={props.onBack}><ChevronLeft />返回</button>
      <div className="d-hero-in">
        <div className="d-art">
          {detail.poster_url
            ? <img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} src={detail.poster_url} alt="" />
            : <div className="d-art-fallback"><Film /><span>{detail.title}</span></div>}
          {Number(detail.rating) > 0 && <span className="d-art-rating"><Star />{Number(detail.rating).toFixed(1)}</span>}
          {subscribed && <Heart className="d-art-heart" fill="currentColor" aria-label="已订阅" />}
          {isTv && missingCount > 0 && <span className="d-art-missing">缺{missingCount}</span>}
        </div>
        <div className="d-info">
          <h2>{detail.title || "影视详情"}</h2>
          {showOriginal && <div className="d-en">{originalTitle}</div>}
          <div className="d-meta">
            {Number(detail.rating) > 0 && <span className="d-rating">★ {Number(detail.rating).toFixed(1)}</span>}
            {detail.year && <span>{detail.year}</span>}
            {genres[0] && <span>{genres[0]}</span>}
            {isTv && (detail.number_of_episodes || totalEpisodes) > 0 &&
              <span>共 {detail.number_of_episodes || totalEpisodes} 集</span>}
            {!isTv && detail.runtime > 0 && <span>{detail.runtime} 分钟</span>}
            {detail.tmdb_id && <span className="d-tmdb">TMDB {detail.tmdb_id}</span>}
          </div>
          <div className="d-tags">
            {genres.slice(0, 3).map(g => <span className="d-badge" key={g}>{g}</span>)}
            <span className="d-badge">{isTv ? "剧集" : "电影"}</span>
            {subscribed && <span className="d-badge gold">已订阅 · 按 TMDB 编号追更</span>}
          </div>
        </div>
        <div className="d-actions">
          <Button className={subscribed ? "d-act-btn ghost sub-on" : "d-act-btn"}
            aria-pressed={subscribed} onClick={props.onToggleSubscription}>
            {subscribed && <Heart fill="currentColor" />}{subscribed ? "已订阅" : "订阅"}
          </Button>
          {inEmby && missing?.emby_url &&
            <a className="d-act-btn ghost d-act-link" href={missing.emby_url} target="_blank" rel="noreferrer">
              <Play />在 Emby 打开
            </a>}
          <Button variant="outline" className="d-act-btn ghost" disabled={props.resourcesLoading}
            onClick={props.onRefreshResources}>
            {props.resourcesLoading ? <LoaderCircle className="animate-spin" /> : <RefreshCw />}刷新资源
          </Button>
        </div>
      </div>
    </div>

    <div className="d-detail-layout">
      <div className="d-primary-column">
      {(detail.overview || props.busy) && <div className="d-card d-syn">
        <h3>简介</h3>
        {detail.tagline && <p className="d-tagline">{detail.tagline}</p>}
        <p>{detail.overview || "正在读取详情…"}</p>
      </div>}

      {people.length > 0 && <div className="d-card d-cast">
        <h3>演职员</h3>
        <div className="d-cast-row">
          {people.map((person, i) => <div className="d-cast-item" key={`${person.name}-${i}`}>
            {person.profile_url
              ? <img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} className="d-face" src={person.profile_url} alt="" loading="lazy" />
              : <div className="d-face d-face-fallback">{String(person.name).slice(0, 1)}</div>}
            <b title={person.name}>{person.name}</b>
            {person.role && <small title={person.role}>{person.role}</small>}
          </div>)}
        </div>
      </div>}

      <div className="d-res">
        <div className="d-sec-head"><h3>渠道资源</h3><span>点标题打开网盘分享或资源站页面</span></div>
        <div className="d-chips" role="tablist" aria-label="资源渠道">
          {(["全部", ...CHANNELS] as const).map(name => {
            const stat = channelStats.find(s => s.name === name);
            const label = name === "全部" ? "全部渠道" : name === "Telegram" ? "TG 频道" : name === "gying" ? "观影" : name;
            const count = name === "全部" ? resources.length
              : stat && stat.total > 0 ? stat.total
              : name === "Telegram" || (name === "Re0" && props.re0Connected) || props.siteConnected[name] ? 0 : "未接入";
            return <button type="button" role="tab" key={name} aria-selected={channelFilter === name}
              className={channelFilter === name ? "on" : ""}
              onClick={() => { setChannelFilter(name); setVisibleCount(10); }}>
              {label}<span>{count}</span>
            </button>;
          })}
        </div>
        <div className="d-chips d-chips-cost" role="tablist" aria-label="网盘类型">
          {([["全部网盘", channelScoped.length], ["115", pan115Total], ["夸克", channelScoped.length - pan115Total]] as const).map(([name, count]) =>
            <button type="button" role="tab" key={name} aria-selected={panFilter === name}
              className={panFilter === name ? "on" : ""}
              onClick={() => { setPanFilter(name); setVisibleCount(10); }}>{name} {count}</button>)}
        </div>
        <div className="d-chips d-chips-cost" role="tablist" aria-label="资源成本">
          {([["全部", costScoped.length], ["免费", freeScoped], ["需积分", costScoped.length - freeScoped]] as const).map(([name, count]) =>
            <button type="button" role="tab" key={name} aria-selected={costFilter === name}
              className={costFilter === name ? "on" : ""}
              onClick={() => { setCostFilter(name); setVisibleCount(10); }}>{name} {count}</button>)}
        </div>
        <p className="d-res-sum">
          {props.resourcesLoading ? "正在搜渠道资源…"
            : resources.length
              ? <>共 <b>{resources.length} 条</b> · 免费 <b>{freeTotal} 条</b> · 需积分 <b>{resources.length - freeTotal} 条</b>
                  {channelStats.filter(s => s.total > 0).map(s =>
                    <span key={s.name}> · {s.name === "Telegram" ? "TG" : s.name === "gying" ? "观影" : s.name} {s.total} 条（免费 {s.free} / 积分 {s.paid}）</span>)}
                  {isTv && missingCount > 0 && <> · 当前缺 {missingCount} 集</>}</>
              : "暂无资源"}
        </p>
        {props.re0Error && (channelFilter === "全部" || channelFilter === "Re0") &&
          <p className="d-res-error" role="status">Re0 搜索失败：{props.re0Error}</p>}
        {["dian115", "hdhaven", "gying"].map(site => props.siteErrors[site] && (channelFilter === "全部" || channelFilter === site) &&
          <p className="d-res-error" role="status" key={site}>{site === "gying" ? "观影" : site} 搜索失败：{props.siteErrors[site]}</p>)}
        {visibleResources.length ? <div className="d-res-list">
          {visibleResources.slice(0, visibleCount).map((resource, index) => {
            const channel = resourceChannel(resource);
            const points = pointsOf(resource);
            const key = transferStateKey(resource);
            const state = props.transferStates[key];
            const isRe0 = channel !== "Telegram";
            const meta = [
              resource.channel_title || resource.channel_id || channel,
              resource.episode_range && resource.episode_range !== "未识别" ? resource.episode_range : "",
              sizeText(resource.size),
            ].filter(Boolean).join(" · ");
            const subtitle = [...tagList(resource.subtitle_languages), ...tagList(resource.subtitle_types)].join(" · ");
            const re0Tags: Array<[string, any]> = isRe0 ? [
              ...tagList(resource.resolution_tags).map(t => [t, MonitorPlay] as [string, any]),
              ...(subtitle ? [[subtitle, Globe] as [string, any]] : []),
              ...tagList(resource.source_tags).map(t => [t, CircleDot] as [string, any]),
              ...(sizeText(resource.size) ? [[sizeText(resource.size), HardDrive] as [string, any]] : []),
              [`${providerOf(resource)} 分享`, Layers],
              ...(resource.episode_range && resource.episode_range !== "未识别" ? [[String(resource.episode_range), FileVideo] as [string, any]] : []),
            ] : [];
            return <article className="d-res-row" key={`${channel}-${resource.channel_id || ""}-${resource.message_id || resource.id || index}`}>
              <div className="d-res-copy">
                {isRe0 && (resource.sharer || resource.published_at || resource.date) &&
                  <span className="d-res-sharer">
                    {resource.sharer && <b>{resource.sharer}</b>}
                    {(resource.published_at || resource.date) &&
                      <i><Clock />发布于 {dateText(resource.published_at || resource.date)}</i>}
                  </span>}
                {resourceLink(resource).href
                  ? <a className="d-res-title-link" href={resourceLink(resource).href} target="_blank" rel="noreferrer"
                      title={resourceLink(resource).label}>
                      <b>{resource.title || resource.matched_title || "未命名资源"}</b><ExternalLink />
                    </a>
                  : <b>{resource.title || resource.matched_title || "未命名资源"}</b>}
                {!isRe0 && <span>{meta}</span>}
                <span className="d-res-tags">
                  {!isRe0 && <em className="d-badge gold">{channel === "Telegram" ? `TG 频道 · ${resource.provider || "夸克"}` : `${channel === "gying" ? "观影" : channel} · ${resource.provider || "115"}`}</em>}
                  {points !== null && points > 0 && !resource.unlocked
                    ? <em className="d-badge gold">{points} 积分</em>
                    : <em className="d-badge green">{resource.unlocked && points ? "已解锁" : "免费"}</em>}
                  {re0Tags.map(([label, Icon]) =>
                    <em className="d-badge teal" key={label}><Icon />{label}</em>)}
                </span>
              </div>
              <Button size="sm" className="d-res-transfer"
                disabled={["processing", "queued", "invalid"].includes(state)}
                onClick={() => props.onTransfer(resource)}>
                {state === "processing" ? "处理中" : state === "queued" ? "已入队" : state === "invalid" ? "已失效" : "转存"}
              </Button>
            </article>;
          })}
          {visibleResources.length > visibleCount &&
            <Button variant="outline" size="sm" className="d-res-more"
              onClick={() => setVisibleCount(c => c + 10)}>
              加载更多（剩余 {visibleResources.length - visibleCount} 条）
            </Button>}
        </div> : !props.resourcesLoading && <p className="d-res-empty">
          {(channelFilter === "dian115" || channelFilter === "hdhaven" || channelFilter === "gying") && !props.siteConnected[channelFilter]
            ? `${channelFilter === "gying" ? "观影" : channelFilter} 渠道尚未接入`
            : channelFilter === "Re0" && !props.re0Connected
              ? "Re0 渠道尚未接入"
              : props.siteErrors[channelFilter]
                ? `${channelFilter === "gying" ? "观影" : channelFilter} 搜索失败：${props.siteErrors[channelFilter]}`
                : "当前筛选下暂无资源"}
        </p>}
      </div>

      </div>
      <aside className="d-detail-sidebar" aria-label="入库状态与影视信息">
      <div className="d-card d-status">
        <h3>入库状态{statusBadge}</h3>
        <div className="d-big">{statusBig}</div>
        <div className={`d-bar${pct >= 100 ? " full" : ""}`} role="progressbar"
          aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
          <i style={{ width: `${pct}%` }} />
        </div>
        {isTv && embyKnown && totalEpisodes > 0 && <div className="d-status-eps">
        {totalEpisodes <= 60 ? <>
          <div className="d-ep-legend">
            <span><i className="lg-have" />已落盘</span>
            <span><i className="lg-miss" />缺集</span>
            <span><i className="lg-none" />未入库</span>
          </div>
          {(() => {
            const active = seasons.find(s => s.season === seasonTab)
              || seasons.find(s => missingList.some(m => m.season === s.season))
              || seasons[seasons.length - 1];
            if (!active) return null;
            const present = new Set(presentList.filter(m => m.season === active.season).map(m => m.episode));
            const miss = new Set(missingList.filter(m => m.season === active.season).map(m => m.episode));
            return <>
              {multiSeason && <div className="d-season-tabs" role="tablist" aria-label="选择季">
                {seasons.map(({ season }) => {
                  const missCount = missingList.filter(m => m.season === season).length;
                  return <button type="button" role="tab" key={season}
                    aria-selected={season === active.season}
                    className={season === active.season ? "on" : ""}
                    onClick={() => { setSeasonTab(season); setEpsExpanded(false); }}>
                    第 {season} 季{missCount > 0 && <span>缺{missCount}</span>}
                  </button>;
                })}
              </div>}
              <div className="d-ep-grid">
                {Array.from({ length: active.count }, (_, i) => active.count - i)
                  .slice(0, epsExpanded ? active.count : 12).map(ep =>
                  <span key={ep} className={`d-ep${present.has(ep) ? " have" : miss.has(ep) ? " miss" : ""}`}>
                    {epLabel(active.season, ep, multiSeason)}
                  </span>)}
              </div>
              {active.count > 12 && <button type="button" className="d-ep-more"
                aria-expanded={epsExpanded} onClick={() => setEpsExpanded(v => !v)}>
                {epsExpanded ? "收起" : `展开全部 ${active.count} 集`}
              </button>}
            </>;
          })()}
        </> : <>
          <p className="d-note">集数多，下面只列待补的 {missingCount} 集。</p>
          {missingCount > 0
            ? <div className="d-ep-grid">
                {[...missingList].sort((a, b) => b.season - a.season || b.episode - a.episode).slice(0, 48).map(m =>
                  <span className="d-ep miss" key={`${m.season}-${m.episode}`}>{epLabel(m.season, m.episode, multiSeason)}</span>)}
                {missingCount > 48 && <span className="d-ep">余 {missingCount - 48} 集</span>}
              </div>
            : <p className="d-note">已播出的集数都已落盘。</p>}
        </>}
      </div>}
        <p className="d-note">{statusNote}</p>
        <div className="d-status-act">
          {!subscribed
            ? <Button className="d-act-btn" onClick={props.onToggleSubscription}>
                {isTv && missingCount > 0 ? "订阅并自动补缺集" : "订阅这部"}
              </Button>
            : isTv && missingCount > 0 &&
              <Button variant="outline" className="d-act-btn ghost" onClick={props.onGoTasks}>去任务看进度</Button>}
        </div>
      </div>

      <div className="d-card d-info-card">
        <h3>更多信息</h3>
        <div className="d-info-rows">
          {infoRows.map(([label, value]) =>
            <div className="d-info-row" key={label}><span>{label}</span><b>{value}</b></div>)}
        </div>
      </div>

      </aside>
    </div>
      {related.length > 0 && <div className="d-rel">
        <div className="d-sec-head"><h3>相关推荐</h3><span>TMDB 推荐 · 点开看详情</span></div>
        <div className="d-rel-grid">
          {related.slice(0, 12).map(item =>
            <button type="button" className="poster-tile" key={item.tmdb_id}
              onClick={() => props.onOpenRelated(item)} aria-label={`查看${item.title}`}>
              <div className="poster-frame">
                {item.poster_url
                  ? <img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} src={item.poster_url} alt="" loading="lazy" />
                  : <div className="poster-placeholder"><Film /></div>}
                <div className="poster-shade" />
                {Number(item.rating) > 0 && <span className="poster-rating"><Star />{Number(item.rating).toFixed(1)}</span>}
                {props.isSubscribedItem(item) && <Heart className="poster-heart" fill="currentColor" aria-label="已订阅" />}
              </div>
              <span className="poster-title">{item.title}</span>
              <span className="poster-meta">{item.year || ""}{item.media_label ? ` · ${item.media_label}` : ""}</span>
            </button>)}
        </div>
      </div>}
  </section>;
}
