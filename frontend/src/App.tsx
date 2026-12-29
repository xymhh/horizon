"use client";

import { Fragment, memo, useCallback, useEffect, useMemo, useState, useRef } from "react";
import {
  Activity, CalendarDays, Check, ChevronDown, ChevronLeft, ChevronRight,
  CircleAlert, Clock3, CloudDownload, CloudUpload, Film, Heart, LoaderCircle, LockKeyhole,
  LogOut, MoreHorizontal, Pause, Play, Plus, Radio, RefreshCw, Search, Settings2,
  SlidersHorizontal, Star, Trash2, Tv, X, Send, Globe, MonitorPlay, HardDrive, Download, Wrench, TriangleAlert,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { toast } from "sonner";
import { Toaster } from "@/components/ui/sonner";
import { AppShell, Logo } from "./layout/AppShell";
import { parseRoute, routeHash, type Screen, type Route, type ExploreTab, type TaskGroup, type ChannelTab } from "./lib/routes";
import DetailPage from "./DetailPage";
import { mockApi } from "@/src/mock";
import { ChannelMessageCard } from "./components/ChannelMessageCard";

type Row = Record<string, any>;
const INITIAL_ROUTE = typeof window !== "undefined" ? parseRoute(window.location.hash) : parseRoute("");
const AI_FIELDS = [
  ["ai_daily_request_budget", "每日请求预算（0 停用）", 300, 0, 1000000],
  ["ai_min_request_interval_seconds", "最短请求间隔（秒）", 15, 1, 300],
  ["ai_batch_min_size", "最小批量", 5, 5, 50],
  ["ai_batch_initial_size", "初始批量", 10, 5, 50],
  ["ai_batch_max_size", "最大批量", 50, 5, 50],
  ["ai_batch_wait_seconds", "实时聚合上限（秒）", 60, 1, 60],
  ["ai_batch_successes_to_grow", "扩容前连续健康满批数", 3, 1, 20],
  ["ai_batch_grow_by", "每次增加标题数", 10, 1, 50],
  ["ai_connect_timeout_seconds", "连接超时（秒）", 15, 1, 120],
  ["ai_read_timeout_seconds", "读取超时（秒）", 180, 15, 900],
  ["ai_max_retries", "每项额外重试次数", 2, 0, 2],
  ["ai_failure_threshold", "连续报错暂停阈值", 3, 1, 1000000],
] as const;

const AI_FIELD_HINTS: Record<string, string> = {
  ai_min_request_interval_seconds: "两次 AI 请求至少隔多久，防限流",
  ai_batch_min_size: "凑够多少个标题才发一批",
  ai_batch_initial_size: "刚启动时每批先发多少个",
  ai_batch_max_size: "每批最多打包多少个标题",
  ai_batch_wait_seconds: "标题不够一批时最多等多久就发",
  ai_batch_successes_to_grow: "连续成功几批后才加大批量",
  ai_batch_grow_by: "加大批量时一次加多少个",
  ai_connect_timeout_seconds: "连 AI 接口的等待上限",
  ai_read_timeout_seconds: "等 AI 回复的上限",
  ai_max_retries: "失败后自动重试几次",
  ai_failure_threshold: "连续报错几次就暂停 AI",
};

function validateAi(settings: Row) {
  for (const [key, label, , min, max] of AI_FIELDS) {
    const n = settings[key];
    if (!Number.isInteger(n) || n < min || n > max) return `${label}须为 ${min} 至 ${max} 的整数`;
  }
  if (settings.ai_batch_min_size > settings.ai_batch_initial_size || settings.ai_batch_initial_size > settings.ai_batch_max_size)
    return "批量须满足最小值 ≤ 初始值 ≤ 最大值";
  if (settings.ai_connect_timeout_seconds > settings.ai_read_timeout_seconds) return "读取超时不能小于连接超时";
  return "";
}

const EMPTY_SETTINGS: Row = {
  enable_channel_monitor: true, monitor_channels: "", max_downloads: 5,
  max_uploads: 2, disk_reserve_gb: 20, cd2_upload_dir: "/CloudNAS/视界/频道", proxy_url: "", dry_run: false,
  ai_identification_enabled: false, ai_api_base_url: "", ai_api_key: "", ai_api_key_configured: false, ai_model: "",
  ...Object.fromEntries(AI_FIELDS.map(([key, , value]) => [key, value])),
};
const FILTERS: Record<string, string[]> = {
  地区: ["全部", "中国", "美国", "日本", "韩国", "英国", "法国"],
  年份: ["全部", ...Array.from({ length: 16 }, (_, i) => String(new Date().getFullYear() - i))],
};
function size(value: unknown) {
  const n = Number(value || 0);
  if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(1)} GB`;
  if (n >= 1024 ** 2) return `${(n / 1024 ** 2).toFixed(0)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${n} B`;
}
function sizeParts(value: unknown): [string, string] {
  const n = Number(value || 0);
  if (n >= 1024 ** 3) return [(n / 1024 ** 3).toFixed(1), "GB"];
  if (n >= 1024 ** 2) return [(n / 1024 ** 2).toFixed(1), "MB"];
  if (n >= 1024) return [(n / 1024).toFixed(1), "KB"];
  return [String(n), "B"];
}
function speedText(value: unknown) {
  const n = Number(value || 0);
  if (!Number.isFinite(n) || n <= 0) return "0 B/s";
  if (n < 1) return "<1 B/s";
  if (n < 10) return `${n.toFixed(1)} B/s`;
  const [v, u] = sizeParts(n);
  return `${Number(v).toLocaleString("zh-CN", { maximumFractionDigits: 1 })} ${u}/s`;
}
function gbText(value: unknown) { return (Number(value || 0) / 1024 ** 3).toFixed(2); }
function percent(item: Row) {
  const done = item._source === "CD2" || item.status === "uploading" || item.status === "pending_upload" ? Number(item.transferred || 0) : Number(item.downloaded || item.transferred || 0);
  return Math.min(100, Math.round(done / Math.max(1, Number(item.total_size || item.size || 1)) * 100));
}
const MOCK_MODE = process.env.NEXT_PUBLIC_MOCK === "1";
async function api(path: string, init?: RequestInit) {
  if (MOCK_MODE) return mockApi(path, init);
  const res = await fetch(`/api${path}`, { credentials: "same-origin", ...init, headers: { "Content-Type": "application/json", ...(init?.headers || {}) } });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `请求失败（${res.status}）`);
  return data;
}
function Poster({ item, subscribed, missing, shareCount, onClick }: { item: Row; subscribed?: boolean; missing?: number; shareCount?: number; onClick: () => void }) {
  return <button className="poster-tile group" onClick={onClick} aria-label={`查看${item.title}`}>
    <div className="poster-frame">
      {item.poster_url ? <img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} src={item.poster_url} alt="" loading="lazy" /> : <div className="poster-placeholder"><Film /></div>}
      <div className="poster-shade" />
      {Number(item.rating) > 0 && <span className="poster-rating"><Star />{Number(item.rating).toFixed(1)}</span>}
      {subscribed && <Heart className="poster-heart" fill="currentColor" aria-label="已订阅" />}
      {missing && missing > 0 && <span className="poster-missing">缺{missing}</span>}
      {shareCount && shareCount > 0 && <span className="poster-share-count">频道 {shareCount}</span>}
    </div>
    <span className="poster-title">{item.title}</span>
    <span className="poster-meta">{item.year || ""}{item.media_label ? ` · ${item.media_label}` : ""}</span>
  </button>;
}
function ChipRow({ label, values, value, onChange }: { label?: string; values: string[]; value: string; onChange: (v: string) => void }) {
  return <div className={`chip-row ${label ? "chip-labeled" : ""}`}>
    {label && <span className="chip-label">{label}</span>}
    <div className="chip-options">{values.map(v => <button key={v} className={`flat-chip ${v === value ? "selected" : ""}`} onClick={() => onChange(v)}>{v}</button>)}</div>
  </div>;
}
function CustomSelect({ label, options, value, onChange }: { label: string; options: { value: string; label: string }[]; value: string; onChange: (v: string) => void }) {
  const [open, setOpen] = useState(false);
  useEffect(() => { const close = (event: KeyboardEvent) => event.key === "Escape" && setOpen(false); window.addEventListener("keydown", close); return () => window.removeEventListener("keydown", close); }, []);
  const selected = options.find(x => x.value === value)?.label || label;
  return <div className="custom-select">
    <button aria-haspopup="listbox" aria-expanded={open} className="select-trigger" onClick={() => setOpen(x => !x)}>{selected}<ChevronDown /></button>
    {open && <div className="select-menu" role="listbox" aria-label={label}>{options.map(option => <button role="option" aria-selected={value === option.value} key={option.value} onClick={() => { onChange(option.value); setOpen(false); }}>{option.label}{value === option.value && <Check />}</button>)}</div>}
  </div>;
}
function App() {
  const [logged, setLogged] = useState(false);
  const [sessionChecked, setSessionChecked] = useState(false);
  const [adminUsername, setAdminUsername] = useState("");
  const [adminPassword, setPassword] = useState("");
  const [authDraft, setAuthDraft] = useState<Row>({});
  const [qr115, setQr115] = useState<Row | null>(null);
  const [tgDraft, setTgDraft] = useState<Row>({});
  const [tgStep, setTgStep] = useState(0);
  const [loginError, setLoginError] = useState("");
  const [screen, setScreen] = useState<Screen>(INITIAL_ROUTE.screen);
  const [exploreTab, setExploreTab] = useState<ExploreTab>(INITIAL_ROUTE.exploreTab);
  const [search, setSearch] = useState("");
  const [items, setItems] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const [channelResults, setChannelResults] = useState<Row[]>([]);
  const [genres, setGenres] = useState<Row[]>([]);
  const [genre, setGenre] = useState("全部");
  const [region, setRegion] = useState("全部");
  const [year, setYear] = useState("全部");
  const [sort, setSort] = useState("popularity.desc");
  const [calendarItems, setCalendarItems] = useState<Row[]>([]);
  const [calendarDate, setCalendarDate] = useState("");
  const [rankings, setRankings] = useState<Row[]>([]);
  const [rankSource, setRankSource] = useState("");
  const [rankMedia, setRankMedia] = useState("全部");
  const [rankView, setRankView] = useState("");
  const [detail, setDetail] = useState<Row | null>(INITIAL_ROUTE.detail ? { tmdb_id: INITIAL_ROUTE.detail.tmdbId, media_type: INITIAL_ROUTE.detail.mediaType, title: "" } : null);
  const [missing, setMissing] = useState<Row | null>(null);
  const [missingById, setMissingById] = useState<Record<string, number>>({});
  const [resources, setResources] = useState<Row[]>([]);
  const [re0Resources, setRe0Resources] = useState<Row[]>([]);
  const [re0ResourceError, setRe0ResourceError] = useState("");
  const [re0ResourceLoading, setRe0ResourceLoading] = useState(false);
  const [siteResources, setSiteResources] = useState<Row[]>([]);
  const [siteResourceErrors, setSiteResourceErrors] = useState<Record<string, string>>({});
  const [siteResourceLoading, setSiteResourceLoading] = useState(false);
  const [expandedChannelGroup, setExpandedChannelGroup] = useState<string>("");
  const [showAllChannelGroups, setShowAllChannelGroups] = useState(false);
  const [subscribed, setSubscribed] = useState<Row[]>([]);
  const [channels, setChannels] = useState<Record<string, Row>>({});
  const [channelId, setChannelId] = useState("");
  const [channelMenu, setChannelMenu] = useState(false);
  const [message, setMessage] = useState<Row | null>(null);
  const [messageSearch, setMessageSearch] = useState("");
  const [rematchResults, setRematchResults] = useState<Row[]>([]);
  const [rematching, setRematching] = useState(false);
  const [ignored, setIgnored] = useState<string[]>([]);
  const [taskGroup, setTaskGroup] = useState<TaskGroup>(INITIAL_ROUTE.taskGroup);
  const [taskPage, setTaskPage] = useState(1);
  const [taskData, setTaskData] = useState<Row>({ items: [], total: 0, pages: 0, counts: {} });
  const [taskActionBusy, setTaskActionBusy] = useState(false);
  const [expandedTaskGroup, setExpandedTaskGroup] = useState("");
  const [allPaused, setAllPaused] = useState(false);
  const taskRequestSequence = useRef(0);
  const taskCache = useRef<Record<string, Row>>({});
  const [taskLoading, setTaskLoading] = useState(false);
  const [settings, setSettings] = useState<Row>(EMPTY_SETTINGS);
  const [settingsLoaded, setSettingsLoaded] = useState(false);
  const [tokenSet, setTokenSet] = useState(false);
  const [tokenDraft, setTokenDraft] = useState("");
  const [aiTesting, setAiTesting] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [rankError, setRankError] = useState("");
  const [settingsError, setSettingsError] = useState("");
  const [integrations, setIntegrations] = useState<Row>({});
  const [credentials, setCredentials] = useState<Row>({});
  const [loginSite, setLoginSite] = useState("");
  const [loginDraft, setLoginDraft] = useState<Row>({});
  const [loginBusy, setLoginBusy] = useState(false);
  const [channelLoginError, setChannelLoginError] = useState("");
  const [channelAccounts, setChannelAccounts] = useState<Row>({});
  const [channelStatus, setChannelStatus] = useState<Row>({});
  const [settingsGroup, setSettingsGroup] = useState("ttd");
  const [settingsQuery, setSettingsQuery] = useState("");
  const [savedSnapshot, setSavedSnapshot] = useState<Row>({});
  const [tgModal, setTgModal] = useState(false);
  const [tgResend, setTgResend] = useState(0);
  const [pan115Modal, setPan115Modal] = useState(false);
  const [pan115Tab, setPan115Tab] = useState<"qr"|"cookie">("qr");
  const [cookie115Draft, setCookie115Draft] = useState("");
  const [cookie115Error, setCookie115Error] = useState("");
  const [cd2State, setCd2State] = useState<"empty"|"saved"|"connected">("empty");
  const [conn, setConn] = useState<Row>({});
  const [connSaved, setConnSaved] = useState<Row>({});
  const [connTesting, setConnTesting] = useState("");
  const [ttd, setTtd] = useState<Row>({});
  const [ttdDraft, setTtdDraft] = useState<Row>({ base_url: "http://ttd:12366" });
  const [ttdBusy, setTtdBusy] = useState(false);
  const [calendarError, setCalendarError] = useState("");
  const [channelError, setChannelError] = useState("");
  const [matchedMessages, setMatchedMessages] = useState<Row[]>([]);
  const [channelPage, setChannelPage] = useState(1);
  const [channelPages, setChannelPages] = useState(0);
  const [channelTotal, setChannelTotal] = useState(0);
  const [channelSync, setChannelSync] = useState<Row>({});
  const [channelTab, setChannelTab] = useState<ChannelTab>(INITIAL_ROUTE.channelTab);
  const [unmatchedStatus, setUnmatchedStatus] = useState("all");
  const [channelCounts, setChannelCounts] = useState<Row>({});
  const [channelOverview, setChannelOverview] = useState<Row>({});
  const [channelQuery, setChannelQuery] = useState("");
  const [channelLoading, setChannelLoading] = useState(false);
  const channelCache = useRef(new Map<string, Row>());
  const channelRequestSeq = useRef(0);
  const [identificationJob, setIdentificationJob] = useState<Row>({ status: "idle", total: 0, completed: 0 });
  const [identificationError, setIdentificationError] = useState("");
  const [bindTmdbId, setBindTmdbId] = useState("");
  const [bindMediaType, setBindMediaType] = useState<"tv" | "movie">("tv");
  const [taskError, setTaskError] = useState("");
  const [transferStates, setTransferStates] = useState<Record<string, string>>({});
  const [detailRefresh, setDetailRefresh] = useState(0);
  const [detailResourcesLoading, setDetailResourcesLoading] = useState(false);

  const notify = useCallback((text: string) => {
    if (!text) return;
    if (/失败|错误|无法|不可用|已失效|超时|不存在|异常|被拒绝|未配置|连接不上/.test(text)) toast.error(text);
    else if (/仍在处理|待确认|请先|稍后|注意/.test(text)) toast.warning(text);
    else toast.success(text);
  }, []);
  const loadSubscriptions = useCallback(async () => {
    try { const data = await api("/subscriptions"); setSubscribed((Array.isArray(data.items) ? data.items : []).filter((item: Row) => Number(item.tmdb_id || 0) > 0)); } catch { notify("订阅列表读取失败，显示的可能不是最新"); }
  }, []);
  const loadQueues = useCallback(async (group: TaskGroup = taskGroup, page: number = taskPage) => {
    const requestSequence = ++taskRequestSequence.current;
    try {
      const result = await api(`/tasks?group=${group}&page=${page}&page_size=10`);
      if (requestSequence !== taskRequestSequence.current) return;
      const next = result || { items: [], total: 0, pages: 0, counts: {} };
      setTaskData(previous => {
        const oldItems = new Map<string, Row>((previous.items || []).map((item: Row) => [String(item.id || item.task_id || item.gopeed_task_id || item.planned_name), item] as [string, Row]));
        const items = (next.items || []).map((item: Row) => {
          const key = String(item.id || item.task_id || item.gopeed_task_id || item.planned_name);
          const old = oldItems.get(key);
          if (old && Object.keys(item).length === Object.keys(old).length && Object.keys(item).every(field => item[field] === old[field])) return old;
          return old ? { ...old, ...item } : item;
        });
        return { ...next, items };
      });
      taskCache.current[`${group}:${page}`] = next;
      setTaskError("");
    } catch (e) { if (requestSequence === taskRequestSequence.current) setTaskError((e as Error).message); }
    finally { if (requestSequence === taskRequestSequence.current) setTaskLoading(false); }
  }, [taskGroup, taskPage]);
  const loadSettings = useCallback(async () => {
    try {
      const [data, token, integrationState, credentialState, authState, connState] = await Promise.all([api("/settings"), api("/cd2/token"), api("/integrations"), api("/channels/credentials"), api("/admin-auth"), api("/connections").catch(() => ({}))]); void api("/ttd").then((t: Row) => { setTtd(t || {}); if (t?.base_url) setTtdDraft({ base_url: t.base_url, username: t.username || "" }); }).catch(() => {}); setConn(connState || {}); setConnSaved(connState || {}); setAuthDraft({ username: authState?.username || "" });
      setSettings({ ...EMPTY_SETTINGS, ...data }); setSavedSnapshot({ ...EMPTY_SETTINGS, ...data, max_unlock_points: credentialState?.max_unlock_points ?? 0 }); setSettingsLoaded(true); setTokenSet(!!token.configured); setCd2State(token.connected ? "connected" : token.configured ? "saved" : "empty");
      if (token.configured && !token.connected) void api("/cd2/test", { method: "POST" }).then(() => setCd2State("connected")).catch(() => {}); setIntegrations(integrationState || {}); setCredentials(credentialState || {}); setSettingsError("");
      void api("/channels/status").then(status => setChannelStatus(status || {})).catch(() => {});
    } catch (e) { setSettingsError((e as Error).message); }
  }, []);
  const loadChannels = useCallback(async () => {
    try { const data = await api("/channels"); setChannels(data || {}); setChannelId(current => current || "all"); setChannelError(""); }
    catch (e) { setChannelError((e as Error).message); }
  }, []);
  const loadExplore = useCallback(async () => {
    setLoading(true); setError("");
    try {
      let data: Row;
      if (search.trim()) {
        const mediaType = exploreTab === "tv" ? "tv" : exploreTab === "movie" ? "movie" : "multi";
        const [tmdbResult, localResult] = await Promise.all([
          api(`/discover/search?q=${encodeURIComponent(search.trim())}&media_type=${mediaType}`),
          api(`/media-resources/search?q=${encodeURIComponent(search.trim())}&media_type=${exploreTab === "tv" ? "tv" : exploreTab === "movie" ? "movie" : ""}`).catch(() => ({ items: [] })),
        ]);
        data = tmdbResult;
        setChannelResults(localResult.items || []);
      } else {
        data = await api(`/discover?media_type=${exploreTab === "tv" ? "tv" : "movie"}&genre=${genre === "全部" ? "" : encodeURIComponent(String(genres.find(x => x.name === genre)?.id || ""))}&region=${region === "全部" ? "" : regionCode(region)}&year=${year === "全部" ? "" : year}&sort_by=${sort}`);
        setChannelResults([]);
      }
      setItems(data.items || []); setTotal(Number(data.total || 0));
    } catch (e) { setItems([]); setChannelResults([]); setError((e as Error).message); }
    finally { setLoading(false); }
  }, [search, exploreTab, genre, genres, region, year, sort]);
  const loadCalendar = useCallback(async () => {
    setCalendarError("");
    try { const data = await api("/calendar"); setCalendarItems(data.items || []); setCalendarDate(data.start || ""); }
    catch (e) { setCalendarItems([]); setCalendarError((e as Error).message); }
  }, []);
  const loadRankings = useCallback(async () => {
    setRankError("");
    try { const data = await api("/rankings"); setRankings(data.sources || []); setRankError(data.error || ""); }
    catch (e) { setRankings([]); setRankError((e as Error).message); }
  }, []);
  useEffect(() => { api("/session").then(data => setLogged(!!data.authenticated)).catch(() => {}).finally(() => setSessionChecked(true)); }, []);
  useEffect(() => {
    if (!logged) return;
    void loadSubscriptions(); void loadSettings(); void loadChannels();
    const timer = window.setInterval(() => { void loadChannels(); }, 10000);
    return () => window.clearInterval(timer);
  }, [logged, loadSubscriptions, loadSettings, loadChannels]);
  useEffect(() => {
    if (!logged || screen !== "tasks") return;
    void loadQueues();
    const timer = window.setInterval(() => { void loadQueues(); }, 2000);
    return () => window.clearInterval(timer);
  }, [logged, screen, taskGroup, taskPage, loadQueues]);
  useEffect(() => { if (!logged || (exploreTab !== "movie" && exploreTab !== "tv")) return; const timer = window.setTimeout(() => void loadExplore(), search ? 300 : 0); return () => window.clearTimeout(timer); }, [logged, loadExplore, exploreTab, search]);
  useEffect(() => { if (!logged) return; let active = true; void api("/channel-messages?channel_id=all&tab=matched&page=1&page_size=1").then(data => { if (active) { setChannelSync(data.sync || {}); setChannelOverview(data.overview || {}); } }).catch(() => {}); return () => { active = false; }; }, [logged]);
  useEffect(() => { if (!logged) return; if (exploreTab === "movie" || exploreTab === "tv") api(`/discover/genres?media_type=${exploreTab}`).then(x => setGenres(x.items || [])).catch(() => setGenres([])); else if (exploreTab === "calendar") void loadCalendar(); else void loadRankings(); }, [logged, exploreTab, loadCalendar, loadRankings]);
  const previousWaiting = useRef(0);
  const loadIdentification = useCallback(async () => {
    try { setIdentificationJob(await api("/channel-identification")); setIdentificationError(""); }
    catch (error) { setIdentificationError(/fetch|network|load failed/i.test((error as Error).message) ? "识别进度读取失败，网络请求未完成" : ((error as Error).message || "识别进度读取失败")); }
  }, []);
  const loadChannelMessages = useCallback(async (page: number, append = false) => {
    if (!channelId) return;
    const seq = ++channelRequestSeq.current;
    const cacheKey = `${channelId}|${channelTab}|${unmatchedStatus}|${channelQuery.trim()}`;
    const apply = (data: Row) => {
      setMatchedMessages(current => append ? [...current, ...(data.items || [])] : (data.items || []));
      setChannelPage(page);
      setChannelPages(Number(data.pages || 0)); setChannelTotal(Number(data.total || 0));
      setChannelSync(data.sync || {}); setChannelCounts(data.counts || {}); setChannelOverview(data.overview || {});
    };
    // 切回看过的页签先用缓存秒开,再后台刷新;旧列表保留不闪空。
    if (page === 1 && !append) { const cached = channelCache.current.get(cacheKey); if (cached) apply(cached); }
    setChannelLoading(true);
    try {
      const data = await api(`/channel-messages?channel_id=${encodeURIComponent(channelId)}&tab=${channelTab}&page=${page}&page_size=20&q=${encodeURIComponent(channelQuery.trim())}${channelTab === "unmatched" && unmatchedStatus !== "all" ? `&status=${unmatchedStatus}` : ""}`);
      if (seq !== channelRequestSeq.current) return; // 快速连切时丢弃过期响应
      apply(data);
      if (page === 1 && !append) {
        channelCache.current.set(cacheKey, data);
        if (channelCache.current.size > 24) channelCache.current.delete(channelCache.current.keys().next().value as string);
      }
      setChannelError("");
    } catch (e) { if (seq === channelRequestSeq.current) setChannelError((e as Error).message); }
    finally { if (seq === channelRequestSeq.current) setChannelLoading(false); }
  }, [channelId, channelTab, channelQuery, unmatchedStatus]);
  const startIdentification = useCallback(async (payload: Row = {}) => {
    try {
      const result = await api("/channel-identification", { method: "POST", body: JSON.stringify(payload) });
      setIdentificationJob(result); setIdentificationError("");
      if (payload.channel_id) { setMessage(null); }
      notify(result.status === "paused" ? result.last_error : "识别任务已提交");
      void loadChannelMessages(1);
    } catch (error) { setIdentificationError(/fetch|network|load failed/i.test((error as Error).message) ? "识别任务提交失败，网络请求未完成" : ((error as Error).message || "识别任务提交失败")); }
  }, [loadChannelMessages]);
  useEffect(() => {
    if (!logged || screen !== "channels") return;
    if (previousWaiting.current > 0 && !identificationJob.ai_waiting && channelTab === "unmatched") void loadChannelMessages(1);
    previousWaiting.current = Number(identificationJob.ai_waiting || 0);
    void loadIdentification();
    const active = ["queued", "running", "waiting"].includes(String(identificationJob.status)) || identificationJob.ai_waiting > 0;
    const timer = window.setInterval(() => void loadIdentification(), active ? 1000 : 15000);
    return () => window.clearInterval(timer);
  }, [logged, screen, loadIdentification, identificationJob.status, identificationJob.ai_waiting, loadChannelMessages, channelTab]);
  useEffect(() => {
    if (!logged || screen !== "channels" || !channelId) return;
    const timer = window.setTimeout(() => void loadChannelMessages(1), channelQuery ? 300 : 0);
    return () => window.clearTimeout(timer);
  }, [logged, screen, loadChannelMessages, channelQuery]);
  useEffect(() => {
    const source = exploreTab === "subscribed" ? subscribed : items;
    const candidates = source.filter(x => (x.media_type === "tv" || !x.media_type) && x.tmdb_id).slice(0, 30);
    if (!candidates.length) { setMissingById({}); return; }
    let active = true;
    Promise.all(candidates.map(async item => {
      try { const data = await api(`/emby/missing/tv/${item.tmdb_id}`); return [String(item.tmdb_id), Number(data.count || 0)] as const; }
      catch { return [String(item.tmdb_id), 0] as const; }
    })).then(entries => { if (active) setMissingById(Object.fromEntries(entries.filter(([, count]) => count > 0))); });
    return () => { active = false; };
  }, [items, subscribed, exploreTab]);
  useEffect(() => {
    if (!detail) return;
    setMissing(null); setResources([]); setRe0Resources([]); setRe0ResourceError("");
    setSiteResources([]); setSiteResourceErrors({});
    setDetailResourcesLoading(true);
    api(`/emby/missing/${detail.media_type}/${detail.tmdb_id}`).then(setMissing).catch(() => setMissing(null));
    api(`/media-resources/${detail.tmdb_id}?title=${encodeURIComponent(detail.title || "")}&media_type=${encodeURIComponent(detail.media_type || "")}`).then(data => setResources(data.items || [])).catch(() => setResources([])).finally(() => setDetailResourcesLoading(false));
    setRe0ResourceLoading(true);
    if (integrations.cloud_logins?.Re0) api("/re0/resources/search", { method: "POST", body: JSON.stringify({ tmdb_id: detail.tmdb_id, title: detail.title, year: detail.year, media_type: detail.media_type }) })
      .then(data => { setRe0Resources(data.items || []); setRe0ResourceError(data.error || ""); })
      .catch(error => { setRe0Resources([]); setRe0ResourceError((error as Error).message); })
      .finally(() => setRe0ResourceLoading(false)); else setRe0ResourceLoading(false);
    setSiteResourceLoading(true);
    Promise.all(["dian115", "hdhaven", "gying"].filter(site => integrations.cloud_logins?.[site]).map(site =>
      api("/sites/resources/search", { method: "POST", body: JSON.stringify({ site, tmdb_id: detail.tmdb_id, title: detail.title, year: detail.year, media_type: detail.media_type }) })
        .then(data => ({ site, items: data.items || [], error: data.error || "" }))
        .catch(error => ({ site, items: [], error: (error as Error).message }))
    )).then(results => {
      setSiteResources(results.flatMap(result => result.items));
      setSiteResourceErrors(Object.fromEntries(results.filter(result => result.error).map(result => [result.site, result.error])));
    }).finally(() => setSiteResourceLoading(false));
  }, [detail?.tmdb_id, detail?.media_type, detail?.title, detailRefresh, integrations.cloud_logins]);
  useEffect(() => {
    if (!detail?.tmdb_id) return;
    const timer = window.setInterval(() => {
      api(`/emby/missing/${detail.media_type}/${detail.tmdb_id}`).then(setMissing).catch(() => undefined);
    }, 30000);
    return () => window.clearInterval(timer);
  }, [detail?.tmdb_id, detail?.media_type]);
  useEffect(() => { const key = (event: KeyboardEvent) => { if (event.key === "Escape") { setDetail(null); setMessage(null); } }; window.addEventListener("keydown", key); return () => window.removeEventListener("keydown", key); }, []);
  useEffect(() => {
    const showToast = (event: Event) => notify(String((event as CustomEvent).detail || ""));
    const retryCalendar = () => void loadCalendar();
    window.addEventListener("horizon-toast", showToast);
    window.addEventListener("horizon-calendar-retry", retryCalendar);
    return () => { window.removeEventListener("horizon-toast", showToast); window.removeEventListener("horizon-calendar-retry", retryCalendar); };
  }, [loadCalendar]);


  const routeSynced = useRef(false);
  useEffect(() => {
    const hash = routeHash({ screen, exploreTab, taskGroup, channelTab, detail: detail?.tmdb_id ? { mediaType: detail.media_type || "movie", tmdbId: Number(detail.tmdb_id) } : null });
    if (window.location.hash === hash) { routeSynced.current = true; return; }
    if (!routeSynced.current) { window.history.replaceState(null, "", hash); routeSynced.current = true; }
    else window.history.pushState(null, "", hash);
  }, [screen, exploreTab, taskGroup, channelTab, detail?.tmdb_id, detail?.media_type]);
  useEffect(() => {
    const apply = () => {
      const route = parseRoute(window.location.hash);
      setScreen(route.screen); setExploreTab(route.exploreTab); setTaskGroup(route.taskGroup); setChannelTab(route.channelTab);
      if (route.detail) {
        setDetail(current => current && Number(current.tmdb_id) === route.detail!.tmdbId && current.media_type === route.detail!.mediaType
          ? current : { tmdb_id: route.detail!.tmdbId, media_type: route.detail!.mediaType, title: "" });
      } else setDetail(null);
    };
    window.addEventListener("hashchange", apply);
    return () => window.removeEventListener("hashchange", apply);
  }, []);
  useEffect(() => {
    if (!logged || !detail?.tmdb_id || detail.title) return;
    let active = true;
    api(`/media/${detail.media_type}/${detail.tmdb_id}`).then(data => { if (active) setDetail(data); }).catch(e => { if (active) setError((e as Error).message); });
    return () => { active = false; };
  }, [logged, detail?.tmdb_id, detail?.media_type, detail?.title]);

  async function login(event: React.FormEvent) {
    event.preventDefault(); setLoginError("");
    try { await api("/login", { method: "POST", body: JSON.stringify({ username: adminUsername, password: adminPassword }) }); setLogged(true); }
    catch (e) { setLoginError((e as Error).message); }
  }
  async function logout() { await api("/logout", { method: "POST" }); setLogged(false); }
  async function saveAdminAuth() { try { const r = await api("/admin-auth", { method: "PUT", body: JSON.stringify(authDraft) }); setAuthDraft({ username: r.username }); notify("视界账号已保存，下次登录用新账号"); } catch (e) { notify((e as Error).message); } }
  async function start115Qr() { try { const r = await api("/115/qrcode/start", { method: "POST" }); setQr115(r); const timer = setInterval(async () => { try { const st = await api(`/115/qrcode/status?uid=${encodeURIComponent(r.uid)}&time=${encodeURIComponent(r.time)}&sign=${encodeURIComponent(r.sign)}`); if (st.logged) { clearInterval(timer); setQr115(null); setPan115Modal(false); notify(`115 登录成功${st.username ? "：" + st.username : ""}`); void loadSettings(); } else if (st.status === -1 || st.status === -2) { clearInterval(timer); setQr115(null); notify("二维码已过期或取消，重新扫码"); } } catch { clearInterval(timer); } }, 2000); } catch (e) { notify((e as Error).message); } }
  async function tgLoginStart() { try { await api("/tg/login/start", { method: "POST", body: JSON.stringify(tgDraft) }); setTgStep(1); setTgResend(60); const t=setInterval(()=>setTgResend(v=>{if(v<=1){clearInterval(t);return 0;}return v-1;}),1000); notify("验证码已发送"); } catch (e) { notify((e as Error).message); } }
  async function tgLoginVerify() { try { const r = await api("/tg/login/verify", { method: "POST", body: JSON.stringify(tgDraft) }); if (r.need_password) { setTgStep(2); notify(r.detail); } else { setTgStep(0); setTgDraft({}); setTgModal(false); void loadSettings(); notify(`TG 登录成功${r.username ? "：" + r.username : ""}`); } } catch (e) { notify((e as Error).message); } }
  async function openDetail(item: Row) {
    window.scrollTo({ top: 0 });
    setBusy(true); setError(""); setDetail({ ...item, media_type: item.media_type || (item.media_label === "剧集" || exploreTab === "tv" ? "tv" : "movie"), tmdb_id: item.tmdb_id || item.id });
    try { const data = await api(`/media/${item.media_type || (item.media_label === "剧集" || exploreTab === "tv" ? "tv" : "movie")}/${item.tmdb_id || item.id}`); setDetail(data); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  const isSubscribed = (item: Row | null | undefined) => {
    if (!item) return false;
    const tmdbId = Number(item.tmdb_id || 0);
    return tmdbId > 0 && subscribed.some(subscription => Number(subscription.tmdb_id || 0) === tmdbId);
  };
  async function toggleSubscription(item: Row) {
    const title = String(item?.matched_title || item?.title || "").trim();
    if (!title) return;
    try {
      const isOn = isSubscribed(item);
      await api("/subscriptions", {
        method: isOn ? "DELETE" : "POST",
        body: JSON.stringify({ title, tmdb_id: Number(item.tmdb_id || 0), media_type: item.media_type || "", poster_url: item.poster_url || "", year: item.year || "", rating: item.rating }),
      });
      await loadSubscriptions(); notify(isOn ? "已取消订阅" : "已加入订阅");
    } catch (e) { notify((e as Error).message); }
  }
  async function testCd2() { try { await api("/cd2/test", { method: "POST" }); setCd2State("connected"); notify("CD2 已连接"); } catch (e) { notify((e as Error).message); } }
  async function save115Cookie() { setCookie115Error(""); try { await api("/115/cookie", { method: "PUT", body: JSON.stringify({ cookie: cookie115Draft.trim() }) }); setCookie115Draft(""); setPan115Modal(false); void loadSettings(); notify("115 登录成功，同盘转存已启用"); } catch (e) { setCookie115Error((e as Error).message); } }
  async function logout115() { try { await api("/115/cookie", { method: "DELETE" }); setPan115Modal(false); void loadSettings(); notify("115 已退出登录"); } catch (e) { setCookie115Error((e as Error).message); } }
  async function logoutTg() { try { await api("/tg/login", { method: "DELETE" }); setTgModal(false); setTgStep(0); void loadSettings(); notify("Telegram 已退出，频道监控暂停"); } catch (e) { notify((e as Error).message); } }
  const aiError = validateAi(settings);
  async function saveSettings(event: React.FormEvent) {
    event.preventDefault(); if(aiError){notify(aiError);return;} if(!settingsLoaded){notify("设置还在读取，稍后再保存");return;} setBusy(true);
    try { const connResult = await api("/connections", { method: "PUT", body: JSON.stringify(conn) }); setConn(connResult || {}); setConnSaved(connResult || {}); const result = await api("/settings", { method: "PUT", body: JSON.stringify(settings) }); setSettings({ ...settings, ...result }); const saved = await api("/channels/credentials", { method: "PUT", body: JSON.stringify({ max_unlock_points: credentials.max_unlock_points ?? 0 }) }); setCredentials(saved || {}); void loadSettings(); notify("设置已保存"); }
    catch (e) { notify((e as Error).message); }
    finally { setBusy(false); }
  }
  async function connectTtd() { setTtdBusy(true); try { const r = await api("/ttd/connect", { method: "POST", body: JSON.stringify(ttdDraft) }); setTtd(r || {}); setTtdDraft({ base_url: r.base_url, username: r.username }); void loadSettings(); notify(`已连接 TTD，${(r.synced || []).join("/")} 已同步`); } catch (e) { notify((e as Error).message); } finally { setTtdBusy(false); } }
  async function resyncTtd() { setTtdBusy(true); try { const r = await api("/ttd/sync", { method: "POST" }); setTtd(r || {}); void loadSettings(); notify("TTD 已重新同步"); } catch (e) { notify((e as Error).message); } finally { setTtdBusy(false); } }
  async function disconnectTtd() { setTtdBusy(true); try { const r = await api("/ttd", { method: "DELETE" }); setTtd(r || {}); void loadSettings(); notify("已断开 TTD，本地配置保留"); } catch (e) { notify((e as Error).message); } finally { setTtdBusy(false); } }
  async function testConnection(target: string) { setConnTesting(target); try { await api("/connections/test", { method: "POST", body: JSON.stringify({ target, ...conn }) }); notify(target === "emby" ? "Emby 连接正常" : "TMDB 连接正常"); } catch (e) { notify((e as Error).message); } finally { setConnTesting(""); } }
  async function submitChannelLogin() {
    if (!loginSite) return;
    setLoginBusy(true); setChannelLoginError("");
    try {
      const result = await api(`/channels/${loginSite}/login`, { method: "POST", body: JSON.stringify(loginDraft) });
      setChannelAccounts({ ...channelAccounts, [loginSite]: result.account || "已登录" });
      setLoginSite(""); setLoginDraft({}); void loadSettings(); notify(`${loginSite} 登录验证成功`);
    } catch (e) { setChannelLoginError((e as Error).message); }
    finally { setLoginBusy(false); }
  }
  async function logoutChannel(site: string) {
    try { await api(`/channels/${site}/login`, { method: "DELETE" }); setChannelAccounts({ ...channelAccounts, [site]: "" }); setLoginSite(""); void loadSettings(); notify(`${site} 已退出登录`); }
    catch (e) { setChannelLoginError((e as Error).message); }
  }
  async function toggleChannelEnabled(site: string, enabled: boolean) {
    setChannelStatus((current: Row) => ({ ...current, [site]: { ...(current[site] || {}), enabled } }));
    try {
      await api(`/channels/${site}/enabled`, { method: "PUT", body: JSON.stringify({ enabled }) });
      notify(enabled ? `${site} 渠道已启用` : `${site} 渠道已停用，不再搜索和报错`);
      void loadSettings();
    } catch (e) { notify((e as Error).message); void loadSettings(); }
  }
  async function testAiSettings() {
    setAiTesting(true);
    try {
      await api("/settings", { method: "PUT", body: JSON.stringify(settings) });
      const result = await api("/settings/ai-test", { method: "POST" });
      notify(result.message || "AI 接口连接成功");
      setSettings(current => ({ ...current, ai_api_key: "", ai_api_key_configured: true }));
    } catch (e) { notify((e as Error).message); }
    finally { setAiTesting(false); }
  }
  async function saveToken() {
    if (!tokenDraft.trim()) return;
    try { await api("/cd2/token", { method: "PUT", body: JSON.stringify({ token: tokenDraft.trim() }) }); setTokenDraft(""); setTokenSet(true); setCd2State("saved"); notify("CD2 令牌已保存，点测试连接确认"); }
    catch (e) { notify((e as Error).message); }
  }
  async function clearToken() {
    try { await api("/cd2/token", { method: "DELETE" }); setTokenSet(false); setTokenDraft(""); setCd2State("empty"); notify("CD2 令牌已清除"); }
    catch (e) { notify((e as Error).message); }
  }
  function transferKey(resource: Row) { return `${resource.channel_id || channelId}:${resource.message_id || resource.id}`; }
  async function pollTransfer(requestId: string, key: string) {
    for (let attempt = 0; attempt < 45; attempt++) {
      await new Promise(resolve => window.setTimeout(resolve, 2000));
      try {
        const status = await api(`/channel-transfers/${encodeURIComponent(requestId)}`);
        setTransferStates(current => ({ ...current, [key]: status.status }));
        if (status.status === "invalid") {
          notify("分享已失效，已删除");
          setMatchedMessages(current => current.filter(item => `${item.channel_id || channelId}:${item.message_id || item.id}` !== key));
          setMessage(current => current && `${current.channel_id || channelId}:${current.message_id || current.id}` === key ? null : current);
          return;
        }
        if (status.status === "queued") { notify("已加入转存队列，正在处理"); return; }
        if (status.status === "failed") { notify(status.message || "插件处理失败"); return; }
      } catch { /* Keep polling while the plugin is processing. */ }
    }
    setTransferStates(current => ({ ...current, [key]: "processing" }));
    notify("仍在处理中，稍后可在任务页查看");
  }
  async function queueChannelTransfer(resource: Row) {
    const key = transferKey(resource);
    if (transferStates[key] === "processing" || transferStates[key] === "queued") return;
    setTransferStates(current => ({ ...current, [key]: "processing" }));
    try {
      const result = await api("/channel-actions", { method: "POST", body: JSON.stringify({ channel_id: resource.channel_id || channelId, message_id: resource.message_id || resource.id, action: "transfer", title: resource.matched_title || resource.title }) });
      if (result.status === "invalid") {
        setTransferStates(current => ({ ...current, [key]: "invalid" }));
        notify("分享已失效，已删除");
        setMatchedMessages(current => current.filter(item => `${item.channel_id || channelId}:${item.message_id || item.id}` !== key));
        setMessage(current => current && `${current.channel_id || channelId}:${current.message_id || current.id}` === key ? null : current);
        return;
      }
      if (result.status === "failed") throw new Error(result.message || "任务创建失败");
      setTransferStates(current => ({ ...current, [key]: "queued" }));
      notify(result.message || "已加入视界下载队列，正在处理");
      if (result.request_id) void pollTransfer(result.request_id, key);
    } catch (e) {
      setTransferStates(current => ({ ...current, [key]: "failed" }));
      notify((e as Error).message);
    }
  }
  async function channelAction(action: "ignore" | "rematch" | "transfer", extra: Row = {}) {
    if (!message) return;
    const messageChannelId = String(message.channel_id || channelId);
    if (action === "transfer") { await queueChannelTransfer({ ...message, ...extra, channel_id: messageChannelId }); void loadChannelMessages(1); return; }
    try {
      const result = await api("/channel-actions", { method: "POST", body: JSON.stringify({ channel_id: messageChannelId, message_id: message.message_id || message.id, action, ...extra }) });
      if (action === "ignore") { setIgnored(x => [...x, `${messageChannelId}:${message.message_id || message.id}`]); setMessage(null); notify("已忽略此消息"); void loadChannelMessages(1); }
      if (action === "rematch") { setMessage(null); setRematchResults([]); setBindTmdbId(""); notify("TMDB 匹配已更新"); void loadChannelMessages(1); }
    } catch (e) { notify(action === "rematch" ? `确认失败，网络请求未完成` : (e as Error).message); }
  }
  async function channelActionForTaskMatch(item: Row, candidate: Row) {
    try {
      const matched = await api("/channel-actions", { method: "POST", body: JSON.stringify({ channel_id: item.channel_id, message_id: item.message_id, action: "rematch", title: candidate.title, tmdb_id: candidate.tmdb_id, media_type: candidate.media_type, year: candidate.year, poster_url: candidate.poster_url, rating: candidate.rating }) });
      notify(matched.message || (matched.queued
        ? `已确认《${candidate.title}》${candidate.year ? `（${candidate.year}）` : ""}，正在下载`
        : `已确认《${candidate.title}》${candidate.year ? `（${candidate.year}）` : ""}，已按当前转存策略处理`));
      void loadQueues();
      void loadChannelMessages(1);
    } catch (error) { notify((error as Error).message); }
  }
  async function transferResource(resource: Row) {
    const channel = resourceChannel(resource);
    if (channel === "Telegram") { await queueChannelTransfer(resource); return; }
    const points = Math.max(0, Number(resource.points || resource.cost_points || 0));
    const paid = points > 0 && !resource.unlocked;
    if (paid && !window.confirm(`该资源需要 ${points} 积分。确认花费积分并转存到 115 吗？`)) return;
    const key = `${channel}:${resource.id || resource.candidate_item_id || resource.slug || resource.share_url}`;
    setTransferStates(current => ({ ...current, [key]: "processing" }));
    try {
      const result = channel === "Re0"
        ? await api("/re0/resources/transfer", { method: "POST", body: JSON.stringify({ resource, confirm_paid: paid, tmdb_id: detail?.tmdb_id, media_type: detail?.media_type, title: detail?.title, year: detail?.year }) })
        : await api("/sites/resources/transfer", { method: "POST", body: JSON.stringify({ site: channel, resource, confirm_paid: paid, tmdb_id: detail?.tmdb_id, media_type: detail?.media_type, title: detail?.title, year: detail?.year }) });
      setTransferStates(current => ({ ...current, [key]: "queued" }));
      notify(result.result?.message || `${channel === "gying" ? "观影" : channel} 资源已提交转存`);
    } catch (error) {
      setTransferStates(current => ({ ...current, [key]: "failed" }));
      notify((error as Error).message);
    }
  }
  async function searchRematch() {
    const query = messageSearch.trim();
    if (!query) return;
    setRematching(true);
    try { const data = await api(`/discover/search?q=${encodeURIComponent(query)}&media_type=multi`); setRematchResults(data.items || []); }
    catch (e) { notify((e as Error).message); }
    finally { setRematching(false); }
  }
  const runTaskAction = useCallback(async (action: string, ids: string[] = [], confirmed = false) => {
    if (taskActionBusy) return;
    setTaskActionBusy(true);
    try {
      const result = await api("/task-actions", { method: "POST", body: JSON.stringify({ action, ids, confirmed }) });
      if (result.failures?.length) notify(`${result.affected || 0} 项已处理，${result.failures.length} 项失败：${result.failures[0].error}`);
      else notify(action === "pause_all" ? "下载任务已暂停" : action === "continue_all" ? "下载任务已启动" : action === "clear_failed" ? `已清理 ${result.affected || 0} 项失败任务` : "任务状态已更新");
      await loadQueues();
    } catch (e) { notify((e as Error).message); }
    finally { setTaskActionBusy(false); }
  }, [taskActionBusy, loadQueues, notify]);
  async function toggleChannelMonitor() {
    const next = !(channelOverview.monitoring ?? settings.enable_channel_monitor);
    try {
      const result = await api("/settings", { method: "PUT", body: JSON.stringify({ ...settings, enable_channel_monitor: next }) });
      setSettings(current => ({ ...current, ...result }));
      setChannelOverview(current => ({ ...current, monitoring: next }));
      notify(next ? "频道监控已继续" : "频道监控已暂停");
    } catch (e) { notify((e as Error).message); }
  }
  async function checkChannelsNow() {
    try {
      const result = await api("/channel-monitor/check", { method: "POST" });
      notify(result.message || "已开始检查频道");
      window.setTimeout(() => void loadChannelMessages(1), 8000);
    } catch (e) { notify((e as Error).message); }
  }
  async function addSubscription(title: string) {
    try { await api("/subscriptions", { method: "POST", body: JSON.stringify({ title }) }); await loadSubscriptions(); notify("已加入订阅"); }
    catch (e) { notify((e as Error).message); }
  }

  const selectedSource = rankings.find(x => x.id === rankSource) || rankings[0];
  const selectedView = selectedSource?.views?.find((x: Row) => x.id === rankView) || selectedSource?.views?.[0];
  const rankItems: Row[] = selectedView?.items || [];
  const channel = channels[channelId];
  const visibleMessages = matchedMessages.filter((item: Row) => channelTab === "processed" || !ignored.includes(`${item.channel_id}:${item.message_id || item.id}`));
  const taskRows: Row[] = Array.isArray(taskData.items) ? taskData.items : [];
  const taskGroups: { id: TaskGroup; label: string; icon: typeof CloudDownload }[] = [
    { id: "download", label: "下载", icon: CloudDownload },
    { id: "upload", label: "上传", icon: CloudUpload },
    { id: "failed", label: "失败", icon: CircleAlert },
  ];

  if (!sessionChecked) return <div className="boot-screen"><LoaderCircle className="animate-spin" />正在连接视界 Horizon</div>;
  if (!logged) return <main className="login-screen"><Card className="login-card"><CardContent>
    <Logo /><h1>视界 Horizon</h1><form onSubmit={login}><label htmlFor="admin-username">用户名</label><Input id="admin-username" autoFocus autoComplete="username" value={adminUsername} onChange={e => setAdminUsername(e.target.value)} placeholder="输入用户名" /><label htmlFor="admin-adminPassword">密码</label><Input id="admin-adminPassword" autoFocus type={"pass" + "word"} autoComplete={"current-" + "pass" + "word"} value={adminPassword} onChange={e => setPassword(e.target.value)} placeholder="输入密码" />{loginError && <p className="form-error" role="alert">{loginError}</p>}<Button className="login-submit" disabled={!adminUsername || !adminPassword}>进入视界 <ChevronRight /></Button></form><p className="login-protection"><LockKeyhole />会话加密保护</p>
  </CardContent></Card></main>;

  return <>
    <Toaster />
    {MOCK_MODE && <div role="status" style={{ position: "fixed", right: 10, bottom: 76, zIndex: 60, padding: "4px 10px", borderRadius: 999, background: "rgba(212,160,32,.92)", color: "#1a1405", fontSize: 12, fontWeight: 700, pointerEvents: "none" }}>预览 · 模拟数据{process.env.NEXT_PUBLIC_BUILD_SHA ? ` · ${String(process.env.NEXT_PUBLIC_BUILD_SHA).slice(0, 7)}` : ""}</div>}
    <AppShell screen={screen} detailOpen={!!detail}
      sub={{ exploreTab, channelTab, taskGroup, settingsGroup,
        onExploreTab: id => { setExploreTab(id as ExploreTab); setSearch(""); },
        onChannelTab: id => setChannelTab(id as ChannelTab),
        onTaskGroup: id => setTaskGroup(id as TaskGroup),
        onSettingsGroup: setSettingsGroup }}
      onNavigate={id => { setDetail(null); setMessage(null); setScreen(id); }}
      onRefresh={() => { void loadQueues(); void loadChannels(); if (exploreTab === "movie" || exploreTab === "tv") void loadExplore(); }}
      onLogout={() => void logout()}>

      {detail && <DetailPage detail={detail} missing={missing} resources={[...resources, ...re0Resources, ...siteResources]}
        subscribed={isSubscribed(detail)} busy={busy}
        resourcesLoading={detailResourcesLoading || re0ResourceLoading || siteResourceLoading}
        re0Connected={!!integrations.cloud_logins?.Re0} re0Error={re0ResourceError}
        siteConnected={{ dian115: !!integrations.cloud_logins?.dian115, hdhaven: !!integrations.cloud_logins?.hdhaven, gying: !!integrations.cloud_logins?.gying }}
        channelEnabled={integrations.channel_enabled || {}}
        siteErrors={siteResourceErrors}
        transferStates={transferStates} isSubscribedItem={isSubscribed}
        onBack={() => setDetail(null)}
        onToggleSubscription={() => void toggleSubscription(detail)}
        onRefreshResources={() => setDetailRefresh(x => x + 1)}
        onTransfer={resource => void transferResource(resource)}
        onOpenRelated={item => void openDetail(item)}
        onGoTasks={() => { setDetail(null); setScreen("tasks"); }} />}
      {!detail && screen === "explore" && <section className="explore-screen">
        <header className="explore-heading">
          <div><p className="eyebrow">HORIZON DISCOVERY</p><h1>发现好内容</h1><p>从热门影视到频道新鲜分享，找到下一部想看的作品。</p></div>
          <div className="search-wrap explore-search"><Search /><Input aria-label="搜索电影或剧集" placeholder="搜索电影、剧集…" value={search} onChange={e => setSearch(e.target.value)} /><button aria-label="清除搜索" onClick={() => setSearch("")}><X /></button></div>
        </header>
        <div className="explore-tabs" role="tablist" aria-label="探索分类">{([['movie','电影'],['tv','剧集'],['calendar','追剧日历'],['rankings','榜单'],['subscribed','已订阅']] as [ExploreTab,string][]).map(([id,label]) => <button role="tab" aria-selected={exploreTab===id} className={exploreTab===id?'active':''} key={id} onClick={() => { setExploreTab(id); setSearch(""); }}>{label}</button>)}</div>
        {(exploreTab === "movie" || exploreTab === "tv") && <>
          {!search.trim() && items[0] && <section className="discovery-feature" aria-label="本期精选">
            <button type="button" className="feature-art" onClick={() => void openDetail(items[0])} aria-label={`查看精选 ${items[0].title}`}>
              {items[0].poster_url ? <img src={items[0].poster_url} alt="" /> : <Film aria-hidden="true" />}
            </button>
            <div className="feature-copy"><span className="feature-kicker"><Star /> 本期精选</span><h2>{items[0].title}</h2><p className="feature-meta">{items[0].year || "近期热门"}{items[0].media_label ? ` · ${items[0].media_label}` : ""}{Number(items[0].rating) > 0 ? ` · ★ ${Number(items[0].rating).toFixed(1)}` : ""}</p><p className="feature-note">热度与口碑精选，打开详情查看可用频道资源和转存选项。</p><Button className="feature-action" onClick={() => void openDetail(items[0])}>查看详情 <ChevronRight /></Button></div>
            <aside className="channel-sync-card" aria-label="频道同步摘要"><div className="sync-card-top"><span className="sync-live-dot" />频道同步</div><strong>{Number(channelSync.stored_count || channelOverview.stored_count || 0).toLocaleString()}</strong><span className="sync-card-caption">已收录消息</span><div className="sync-card-foot"><span>{channelOverview.monitoring === false ? "监控已暂停" : "频道监控运行中"}</span><span>{channelSync.backfill_complete ? "回填完成" : channelSync.stored_count ? "回填进行中" : "持续同步"}</span></div><button type="button" onClick={() => setScreen("channels")}>查看频道动态 <ChevronRight /></button></aside>
          </section>}
          <section className="filter-panel" aria-label="影视筛选"><div className="filter-panel-heading"><div><span className="eyebrow">BROWSE</span><h2>筛选与排序</h2></div><span>{total ? `${total.toLocaleString()} 个结果` : "发现影视"}</span></div><div className="filter-strip"><ChipRow label="类型" values={["全部", ...genres.map(x => x.name)]} value={genre} onChange={setGenre} /><ChipRow label="地区" values={FILTERS["地区"]} value={region} onChange={setRegion} /><ChipRow label="年份" values={FILTERS["年份"]} value={year} onChange={setYear} /><div className="sort-control"><SlidersHorizontal /><CustomSelect label="排序" value={sort} onChange={setSort} options={[{value:"popularity.desc",label:"最热门"},{value:"vote_average.desc",label:"评分最高"},{value:"release_date.desc",label:"最新上映"},{value:"first_air_date.desc",label:"最新开播"}]} /></div></div>
          </section>
          <div className="poster-wall-heading"><div><span className="eyebrow">COLLECTION</span><h2>{search.trim() ? "搜索结果" : exploreTab === "tv" ? "热门剧集" : "热门电影"}</h2></div><span>{total ? `共 ${total.toLocaleString()} 条` : "持续更新"}</span></div>
          {error && <InlineMessage text={error} retry={() => void loadExplore()} />}
          {loading ? <div className="poster-grid">{Array.from({length:12},(_,i)=><div className="poster-skeleton" key={i}/>)}</div> : items.length ? <div className="poster-grid">{items.map((item,i) => <Poster key={`${item.tmdb_id}-${i}`} item={item} subscribed={isSubscribed(item)} missing={missingById[String(item.tmdb_id)]} shareCount={channelResults.find(group => Number(group.tmdb_id) === Number(item.tmdb_id))?.share_count} onClick={() => void openDetail(item)} />)}</div> : !error && <EmptyState title="没有匹配的影视" detail="更换筛选条件或搜索其他片名。" />}
          {search.trim() && channelResults.length > 0 && <section className="channel-search-results"><h2>频道资源 <span>{channelResults.reduce((sum, group) => sum + Number(group.share_count || 0), 0)} 条分享</span></h2><div className="channel-result-list">{(showAllChannelGroups ? channelResults : channelResults.slice(0, 5)).map(group => { const key = String(group.tmdb_id || group.title); const expanded = expandedChannelGroup === key; return <article className="channel-result-group" key={key}><button type="button" className="channel-result-card" aria-expanded={expanded} onClick={() => { setExpandedChannelGroup(expanded ? "" : key); }}><div className="channel-result-poster">{group.poster_url ? <img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} src={group.poster_url} alt="" /> : <Film aria-hidden="true" />}</div><div className="channel-result-copy"><b>{group.title}{group.year ? `（${group.year}）` : ""}</b><span>{group.share_count} 条分享 · 最近 {formatMessageTime(group.latest_time)}</span><small>{group.channels.map((id: string) => channels[id]?.title || id).join("、")}</small></div><ChevronDown className={expanded ? "rotated" : ""} /></button>{expanded && <ResourceList resources={group.items || []} transferStates={transferStates} onTransfer={transferResource} />}</article>; })}</div>{channelResults.length > 5 && <Button className="channel-show-all" variant="outline" size="sm" onClick={() => setShowAllChannelGroups(value => !value)}>{showAllChannelGroups ? "收起频道资源" : `查看全部 ${channelResults.length} 个分组`}</Button>}</section>}
          {total > items.length && <p className="result-count">共 {total.toLocaleString()} 条 TMDB 结果</p>}
        </>}
        {exploreTab === "calendar" && <CalendarView items={calendarItems} start={calendarDate} error={calendarError} open={item => void openDetail(item)} />}
        {exploreTab === "rankings" && <>
          {rankings.length ? <>
            <div className="rank-filters"><ChipRow label="来源" values={rankings.map(x=>x.label)} value={selectedSource?.label || ""} onChange={v => { const source=rankings.find(x=>x.label===v); setRankSource(source?.id||""); setRankView(""); }} /><ChipRow label="类型" values={["全部","电影","剧集"]} value={rankMedia} onChange={setRankMedia} /><ChipRow label="榜单" values={(selectedSource?.views||[]).map((x:Row)=>x.label)} value={selectedView?.label||""} onChange={v=>setRankView(selectedSource?.views?.find((x:Row)=>x.label===v)?.id||"")} /></div>
            <div className="poster-grid">{rankItems.filter(x => rankMedia === "全部" || x.media_label === rankMedia).map((item,i)=><Poster key={`${item.id}-${i}`} item={item} subscribed={isSubscribed(item)} missing={missingById[String(item.tmdb_id)]} onClick={()=>void openDetail(item)} />)}</div>
          </> : <EmptyState title="榜单暂无缓存" detail={rankError || "TMDB 榜单暂时不可用。"} />}
        </>}
        {exploreTab === "subscribed" && <>{subscribed.length ? <>
          <p className="settings-help">订阅只认 TMDB 编号，频道新消息匹配上已订阅编号且 Emby 缺集才自动转存。</p>
          {([["缺集待补", subscribed.filter(x=>Number(missingById[String(x.tmdb_id)]||0)>0)],["暂无缺集", subscribed.filter(x=>!(Number(missingById[String(x.tmdb_id)]||0)>0))]] as [string,Row[]][]).map(([label,group])=>group.length>0&&<section key={label} className="channel-search-results"><h2>{label} <span>{group.length} 部</span></h2><div className="poster-grid">{group.map(item=><Poster key={item.tmdb_id} item={{...item, media_label:item.media_label||(item.media_type==="tv"?"剧集":"电影")}} subscribed missing={missingById[String(item.tmdb_id)]} onClick={()=>void openDetail(item)} />)}</div></section>)}
        </> : <EmptyState title="还没有已订阅" detail="在电影、剧集或榜单详情里点订阅，按 TMDB 编号加入。" />}</>}
      </section>}
            {!detail && screen === "channels" && message && <section className="channel-detail-page" aria-label="频道消息详情">
        <button type="button" className="d-back channel-detail-back" onClick={()=>setMessage(null)}><ChevronLeft />返回频道</button>
        <div className="channel-detail-hero">
          <div className="channel-detail-art">{message.poster_url ? <img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} src={message.poster_url} alt="" /> : <Film aria-hidden="true" />}</div>
          <div className="channel-detail-copy">
            <h2>{message.tmdb_id ? formatMatchedLabel(message) : message.title || "频道消息"}</h2>
            {message.tmdb_id && message.title && message.title !== formatMatchedLabel(message) && <p className="channel-detail-raw">{message.title}</p>}
            <p className="message-time">{message.channel_title||message.channel_id||""} · {formatMessageTime(message.date)} · {message.match_status === "needs_confirmation" ? `TMDB 版本待确认${message.match_reason?` · ${message.match_reason}`:""}` : message.tmdb_id ? `TMDB 已匹配 · 编号 ${message.tmdb_id}` : `未匹配 TMDB${message.match_reason?` · ${message.match_reason}`:" · 标题没对上 TMDB 条目"}`}</p>
          </div>
        </div>
        <div className="channel-detail-body">{message.text && <p className="message-body">{message.text}</p>}<div className="message-actions"><Button disabled={["processing", "queued", "invalid"].includes(transferStates[`${message.channel_id || channelId}:${message.message_id || message.id}`])} onClick={()=>void channelAction("transfer", { title: message.matched_title || message.title })}>{message.match_status === "needs_confirmation" ? (transferStates[`${message.channel_id || channelId}:${message.message_id || message.id}`] === "queued" ? "待确认" : "选择版本后转存") : transferStates[`${message.channel_id || channelId}:${message.message_id || message.id}`] === "processing" ? "处理中" : transferStates[`${message.channel_id || channelId}:${message.message_id || message.id}`] === "queued" ? "已入队" : transferStates[`${message.channel_id || channelId}:${message.message_id || message.id}`] === "invalid" ? "已失效" : "转存到 115"}</Button><Button variant={isSubscribed(message)?"default":"outline"} disabled={!message.tmdb_id} onClick={()=>void toggleSubscription(message)}><Heart fill={isSubscribed(message)?"currentColor":"none"}/>{!message.tmdb_id ? "绑定后订阅" : isSubscribed(message)?"取消订阅":"订阅"}</Button><Button variant="outline" onClick={()=>void channelAction("ignore")}>忽略此消息</Button></div>{!message.tmdb_id && <Button variant="outline" onClick={()=>void startIdentification({channel_id:String(message.channel_id||channelId),message_id:Number(message.message_id||message.id)})}>重新识别此条</Button>}{message.match_status === "needs_confirmation" && Array.isArray(message.match_candidates) && message.match_candidates.length > 0 && <div className="match-candidates"><b>请选择正确版本</b>{message.match_candidates.map((candidate:Row)=><button type="button" key={candidate.tmdb_id} onClick={()=>void channelAction("rematch", {title:candidate.title,tmdb_id:candidate.tmdb_id,media_type:candidate.media_type,year:candidate.year,poster_url:candidate.poster_url,rating:candidate.rating})}><span>{candidate.poster_url && <img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} src={candidate.poster_url} alt="" />}</span><strong>{candidate.title}</strong><small>{candidate.year || "年份未知"} · {candidate.media_label || (candidate.media_type === "tv" ? "电视剧" : "电影")}{candidate.episode_count ? ` · ${candidate.episode_count} 集` : ""}</small></button>)}</div>}<div className="bind-tmdb"><label className="setting-label">手动绑定 TMDB 编号</label><div className="bind-row"><div className="bind-type">{([["tv","剧集"],["movie","电影"]] as ["tv"|"movie",string][]).map(([id,label])=><button type="button" key={id} className={bindMediaType===id?"active":""} onClick={()=>setBindMediaType(id)}>{label}</button>)}</div><Input inputMode="numeric" aria-label="TMDB 编号" value={bindTmdbId} onChange={e=>setBindTmdbId(e.target.value.replace(/\D/g,""))} placeholder="如 106449" /><Button variant="outline" disabled={!bindTmdbId} onClick={()=>void channelAction("rematch",{tmdb_id:Number(bindTmdbId),media_type:bindMediaType})}>绑定</Button></div></div><label className="setting-label">重新匹配片名<Input value={messageSearch} onChange={e=>setMessageSearch(e.target.value)} placeholder={message.title} /></label><Button variant="outline" disabled={!messageSearch.trim()||rematching} onClick={()=>void searchRematch()}>{rematching&&<LoaderCircle className="animate-spin"/>}搜索 TMDB 匹配</Button>{rematchResults.length>0&&<div className="rematch-results">{rematchResults.map((item,i)=><button key={`${item.tmdb_id}-${i}`} onClick={()=>void channelAction("rematch",{title:item.title,tmdb_id:item.tmdb_id,media_type:item.media_type,year:item.year,poster_url:item.poster_url,rating:item.rating})}><span>{item.title}</span><small>{item.year} · {item.media_label} · TMDB</small></button>)}</div>}{message.link&&<a className="share-link" href={message.link} target="_blank" rel="noreferrer">打开分享链接 <ChevronRight /></a>}</div>
      </section>}
      {!detail && screen === "channels" && !message && <section className="channel-screen">
        <header className="section-page-heading"><div><p className="eyebrow">CHANNEL ACTIVITY</p><h1>频道动态</h1><p>查看匹配内容、可转存资源与待识别消息。</p></div></header>
        {(()=>{const monitoring=channelOverview.monitoring ?? settings.enable_channel_monitor;return <div className="channel-overview" aria-label="频道监控总览"><div className="channel-overview-head"><div><span className={`channel-ov-dot${monitoring?" on":""}`}/><b>{monitoring?"频道监控运行中":"频道监控已暂停"}</b><small>每 {Math.round(Number(channelOverview.interval_seconds||300)/60)} 分钟检查{channelOverview.last_check_at?` · 上次 ${formatMessageTime(channelOverview.last_check_at)}`:""}</small></div>
          <div className="channel-overview-actions"><button type="button" className="channel-icon-btn" aria-label="立即检查" title="立即检查" onClick={()=>void checkChannelsNow()}><RefreshCw/></button><button type="button" className="channel-icon-btn" aria-label={monitoring?"暂停监控":"继续监控"} title={monitoring?"暂停监控":"继续监控"} onClick={()=>void toggleChannelMonitor()}>{monitoring?<Pause/>:<Play/>}</button></div></div><div className="channel-overview-stats"><div><b>{countText(channelCounts.matched)}</b><span>已匹配</span></div><div><b>{countText(channelCounts.transferable)}</b><span>可转存</span></div><div><b>{countText(channelCounts.unmatched)}</b><span>待识别</span></div><div><b>{countText(channelSync.stored_count)}</b><span>{channelSync.backfill_complete?"已同步消息":"同步消息"}</span></div></div></div>;})()}
        <div className="channel-toolbar">
          <div className="channel-select-wrap"><button className="channel-select" aria-expanded={channelMenu} onClick={()=>setChannelMenu(x=>!x)}><Radio /><span>{channelId==="all"?"全部频道":channel ? channel.title || channelId : "选择频道"}</span><ChevronDown /></button>{channelMenu && <div className="channel-menu" role="listbox"><button role="option" aria-selected={channelId==="all"} onClick={()=>{setChannelId("all");setChannelMenu(false);}}><span className="channel-status" />全部频道<small>{countText(Object.values(channels).reduce((sum:number,info:Row)=>sum+Number(info.messages_total||0),0))} 条</small></button>{Object.entries(channels).map(([id,info])=><button key={id} role="option" aria-selected={id===channelId} onClick={()=>{setChannelId(id);setChannelMenu(false);}}><span className="channel-status" />{info.title || id}<small>{info.username ? `@${info.username} · ` : ""}{countText(info.messages_total)} 条</small></button>)}</div>}</div>
          <div className="search-wrap channel-search"><Search /><Input aria-label="搜索频道剧名" placeholder="搜索剧名或原标题…" value={channelQuery} onChange={e=>setChannelQuery(e.target.value)} /><button aria-label="清除搜索" onClick={()=>setChannelQuery("")}><X /></button></div>
        </div>
        {channelTab === "unmatched" && (() => {
          const job = identificationJob;
          const status = String(job.status || "idle");
          const total = Number(job.total || 0);
          const completed = Math.min(Number(job.completed || 0), total || Number(job.completed || 0));
          const matched = Number(job.matched || 0);
          const needs = Number(job.needs_confirmation || 0);
          const failed = Number(job.failed || 0);
          const filtered = Number(job.filtered || 0);
          const other = Math.max(0, completed - matched - needs - failed - filtered);
          const aiWaiting = Number(job.ai_waiting || 0);
          const usage = job.ai_usage || {};
          const active = ["queued", "running", "waiting"].includes(status);
          const percent = total > 0 ? Math.min(100, Math.round(completed / total * 100)) : 0;
          const stageText = status === "waiting" || aiWaiting > 0 ? "AI 抽取标题并核对候选" : String(job.stage || "").toLowerCase() === "ai" ? "AI 抽取标题并核对候选" : "规则清洗标题并向 TMDB 核对";
          const lastError = String(job.last_error || "");
          const failureHint = /TMDB/.test(lastError) && /HTTP|超时|失败/.test(lastError)
            ? "TMDB 暂时连不上，不是剧名的问题，失败项可稍后重试。"
            : lastError;
          const title = identificationError ? "识别进度读取失败"
            : status === "waiting" ? "识别等待中"
            : active ? "正在识别未匹配消息"
            : status === "completed" && failed > 0 ? `本轮识别完成，${failed.toLocaleString()} 条失败`
            : status === "completed" ? "本轮识别完成"
            : status === "failed" ? "本轮识别失败"
            : status === "paused" ? "识别已暂停"
            : "未匹配识别";
          const subtitle = identificationError ? identificationError
            : active ? `当前阶段：${stageText}${aiWaiting > 0 ? ` · AI 等待 ${aiWaiting.toLocaleString()} 条` : ""}${usage.paused_reason ? ` · 等待重试 · ${usage.paused_reason}${Number(usage.retry_seconds || 0) > 0 ? `，${Number(usage.retry_seconds)} 秒后重新检查` : ""}` : lastError ? ` · 最近错误：${lastError}` : ""}`
            : status === "completed" && failed > 0 ? `${failureHint}${needs > 0 ? ` 待确认的 ${needs.toLocaleString()} 条需要选版本。` : ""}`
            : status === "completed" ? (needs > 0 ? `待确认的 ${needs.toLocaleString()} 条需要选版本，其余已处理完。` : "这一轮没有留下需要你处理的消息。")
            : status === "failed" ? (failureHint || "识别没有跑完，可以重试失败项，或重新识别。")
            : status === "paused" ? (lastError || "TMDB 自动匹配已暂停，在设置里开启后可继续。")
            : "把频道里没对上 TMDB 的消息逐条识别，结果分自动匹配、待确认和失败三类。";
          const budget = Number(usage.budget ?? 300);
          const remaining = Number(usage.remaining ?? budget);
          const lowBudget = job.ai_usage && budget > 0 && remaining <= budget * 0.2;
          const stats: [string, number, string, (() => void) | null][] = [
            ["自动匹配", matched, "本轮 · 点此查看", () => setChannelTab("matched")],
            ["待确认", needs, "本轮 · 点此筛选", () => setUnmatchedStatus("needs_confirmation")],
            ["失败", failed, "本轮 · 点此筛选", () => setUnmatchedStatus("failed")],
          ];
          if (filtered > 0) stats.push(["已过滤", filtered, "非影视内容", null]);
          if (other > 0) stats.push(["未识别", other, "没找到候选", () => setUnmatchedStatus("other")]);
          return <section className="ident-card" aria-live="polite" aria-label="未匹配识别状态">
            <div className="ident-head">
              <div className="ident-copy">
                <div className="ident-title"><span className={`ident-dot${active ? " run" : failed > 0 && !active ? " warn" : ""}`} />{title}</div>
                <p className="ident-sub">{subtitle}{lowBudget ? ` AI 今日额度剩余 ${remaining.toLocaleString()} 次。` : ""}</p>
              </div>
              <div className="ident-actions">
                {identificationError ? <>
                  <Button variant="outline" onClick={() => void loadIdentification()}>刷新进度</Button>
                  <Button onClick={() => void startIdentification({})}>识别未匹配</Button>
                </> : active ? <Button variant="outline" onClick={() => void loadIdentification()}>刷新进度</Button> : <>
                  {needs > 0 && <Button onClick={() => setUnmatchedStatus("needs_confirmation")}>查看待确认</Button>}
                  {failed > 0 && <Button variant="outline" onClick={() => void startIdentification({ retry_failed: true })}>重试失败项</Button>}
                  <Button variant={needs > 0 || failed > 0 ? "outline" : "default"} onClick={() => void startIdentification({})}>{total > 0 ? "再次识别" : "识别未匹配"}</Button>
                </>}
              </div>
            </div>
            {active && total > 0 && <>
              <div className="ident-bar" role="progressbar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${percent}%` }} /></div>
              <div className="ident-meta"><span>已处理 {completed.toLocaleString()} / {total.toLocaleString()} 条（{percent}%）</span><span>自动匹配 {matched.toLocaleString()} · 待确认 {needs.toLocaleString()} · 失败 {failed.toLocaleString()}</span></div>
            </>}
            {!active && total > 0 && <div className="ident-stats">
              {stats.map(([label, value, hint, onClick]) => onClick
                ? <button type="button" className="ident-stat" key={label} onClick={onClick}><span>{label}</span><b>{value.toLocaleString()}</b><small>{hint}</small></button>
                : <div className="ident-stat" key={label}><span>{label}</span><b>{value.toLocaleString()}</b><small>{hint}</small></div>)}
            </div>}
            <details className="ident-details">
              <summary>详情</summary>
              <div>本轮共 {total.toLocaleString()} 条 · 已处理 {completed.toLocaleString()} 条 · AI 等待 {aiWaiting.toLocaleString()} 条</div>
              {job.ai_usage && <div>每批目标 {Number(usage.batch_size ?? 10)} · 上批 {Number(usage.last_batch || 0)} · 请求中 {Number(usage.active || 0)} · 待处理标题 {Number(usage.pending_titles || 0)}</div>}
              {job.ai_usage && <div>AI 今日请求 {Number(usage.requests || 0)} / {budget} · 识别剧数 {Number(usage.identified_titles || 0)} · 缓存命中 {Number(usage.cache_hits || 0).toLocaleString()} · 预算剩余 {remaining.toLocaleString()}</div>}
              {lastError && <div>最近错误：{lastError}</div>}
              {usage.paused_reason && <div>{aiWaiting > 0 ? "等待重试 · " : ""}{usage.paused_reason}{aiWaiting > 0 && Number(usage.retry_seconds || 0) > 0 ? ` · ${Number(usage.retry_seconds)} 秒后重新检查` : ""}</div>}
            </details>
          </section>;
        })()}
        <div className="channel-tabs" role="tablist" aria-label="频道消息筛选">{([["matched","已匹配"],["transferable","可转存"],["processed","已处理"],["unmatched","未匹配"]] as [typeof channelTab,string][]).map(([id,label])=><button type="button" role="tab" aria-selected={channelTab===id} className={channelTab===id?"active":""} key={id} onClick={()=>setChannelTab(id)}>{label}<b>{countText(channelCounts[id])}</b></button>)}</div>
        {channelTab === "unmatched" && <div className="unmatched-filter" role="group" aria-label="未匹配状态筛选">
          {([["all", "全部", channelCounts.unmatched], ["needs_confirmation", "待确认", channelCounts.unmatched_needs_confirmation], ["failed", "失败", channelCounts.unmatched_failed], ["other", "未识别", channelCounts.unmatched_other]] as [string, string, unknown][]).map(([id, label, count]) => <button type="button" key={id} aria-pressed={unmatchedStatus === id} className={unmatchedStatus === id ? "active" : ""} onClick={() => setUnmatchedStatus(id)}>{label}<b>{countText(count)}</b></button>)}
        </div>}
        {channelError && <InlineMessage text={channelError} retry={()=>void loadChannelMessages(1)} />}
        {channelSync.last_error && <div className="channel-progress">{channelSync.last_error}</div>}
        {visibleMessages.length ? <div className={`message-list${channelLoading ? " loading" : ""}`} aria-busy={channelLoading}>{visibleMessages.map((item:Row)=>{const key=`${item.channel_id}:${item.message_id||item.id}`;const subscribed=!!item.subscribed||isSubscribed(item);const badge=channelProcessBadge(item,subscribed,transferStates[key]);const open=()=>{setMessage(item);setMessageSearch("");setRematchResults([]);setBindTmdbId("");};return <ChannelMessageCard key={key} item={item} subscribed={subscribed} onOpen={open}
          title={item.tmdb_id ? formatMatchedLabel(item) : item.title || item.name || "频道消息"}
          rawTitle={item.tmdb_id ? (item.title || item.name || "") : item.match_status==="needs_confirmation" ? `待确认版本 · ${item.match_reason||"同名多版本"}` : `未匹配${item.match_reason?` · ${item.match_reason}`:""}`}
          channelTime={`${item.channel_title||item.channel_id} · ${formatMessageTime(item.date)}`}
          badgeLabel={badge.label} badgeKind={badge.kind} />;})}</div> : !channelError && <EmptyState title={channelLoading?"正在读取频道消息":channelTab==="unmatched"?"暂无未匹配消息":channelTab==="processed"?"暂无已处理消息":channelTab==="transferable"?"暂无可转存消息":"暂无匹配消息"} detail={channelTab==="matched"?"默认只展示已匹配 TMDB 的消息，未匹配在未匹配页签里。":"换个页签或频道看看。"} />}
        {channelPage < channelPages && <Button className="channel-load-more" variant="outline" disabled={channelLoading} onClick={()=>void loadChannelMessages(channelPage+1,true)}>{channelLoading?"读取中…":`加载更多（共 ${channelTotal} 条）`}</Button>}
      </section>}
      {!detail && screen === "tasks" && <section className="tasks-screen">
        <header className="section-page-heading"><div><p className="eyebrow">TRANSFER CENTER</p><h1>任务中心</h1><p>跟踪下载、上传进度与需要处理的失败任务。</p></div></header>
        {taskError && <InlineMessage text={taskError} retry={()=>void loadQueues()} />}
        {(()=>{const sum=taskData.summary||{};const free=Number(sum.disk_free||0);const total=Number(sum.disk_total||0);const reserve=Number(settings.disk_reserve_gb||20);const low=free>0&&free<reserve*1024**3;const [dv,du]=sizeParts(sum.download_speed||0);const [uv,uu]=sizeParts(sum.upload_speed||0);const [fv,fu]=sizeParts(free);return <section className="task-overview" aria-label="任务与磁盘总览"><div className="task-overview-heading"><div><span className="eyebrow">LIVE TRANSFERS</span><h2>传输状态</h2></div><span>{Object.values(taskData.counts||{}).reduce((count: number,value: unknown)=>count+Number(value||0),0)} 项任务</span></div><div className="task-ov-row">
          <div className="task-ov"><div className="task-ov-lab"><span className="down">↓</span>下载中 {Number(sum.downloading||0)}</div><div className="task-ov-val">{dv} <small>{du}/s</small></div></div>
          <div className="task-ov"><div className="task-ov-lab"><span className="up">↑</span>上传中 {Number(sum.uploading||0)}</div><div className="task-ov-val">{uv} <small>{uu}/s</small></div></div>
          <div className="task-ov"><div className="task-ov-lab">磁盘剩余</div><div className={`task-ov-val${low?" low":""}`}>{fv} <small>{fu}</small></div></div>
        </div>{total>0&&<><div className="task-disk-bar"><i className={low?"low":""} style={{width:`${Math.min(100,Math.round(free/total*100))}%`}}/></div><div className="task-disk-note"><span>下载目录</span><span className={low?"low":""}>{low?`低于 ${reserve} GB，已暂停下载`:`低于 ${reserve} GB 自动暂停下载`}</span></div></>}</section>;})()}
        <div className="task-tabrow"><div className="task-group-label"><span>任务队列</span><small>下载 · 上传 · 失败</small></div>
          <div className="task-center-tabs" role="tablist" aria-label="任务分组">{taskGroups.map(group=>{return <button type="button" role="tab" aria-selected={taskGroup===group.id} aria-controls="task-center-panel" className={taskGroup===group.id?"active":""} key={group.id} onClick={()=>{if(group.id===taskGroup)return;setTaskGroup(group.id);setTaskPage(1);setTaskLoading(true);setTaskData(prev=>taskCache.current[`${group.id}:1`]||{...prev,items:[],pages:0,total:0});}}><span>{group.label}</span><b>{Number(taskData.counts?.[group.id] || 0)}</b></button>;})}</div>
          <button type="button" className={`task-pause-all${allPaused?" on":""}`} disabled={taskActionBusy} aria-label={allPaused?"全部启动":"全部暂停"} title={allPaused?"全部启动":"全部暂停"} onClick={()=>{void runTaskAction(allPaused?"continue_all":"pause_all");setAllPaused(x=>!x);}}>{allPaused?<Play/>:<Pause/>}</button>
        </div>
        {taskRows.length ? <div className="task-center-list" id="task-center-panel" role="tabpanel" aria-label={taskGroups.find(x=>x.id===taskGroup)?.label}>{renderTaskRows(taskRows, expandedTaskGroup, setExpandedTaskGroup, taskActionBusy, runTaskAction, taskGroup, Number(settings.max_downloads||5), Number(settings.max_uploads||5))}</div> : <div id="task-center-panel" role="tabpanel"><EmptyState title={taskLoading?"正在读取任务…":`暂无${taskGroups.find(x=>x.id===taskGroup)?.label || ""}任务`} detail="任务状态变化后会自动出现在这里。" /></div>}
        {Number(taskData.pages || 0) > 1 && <div className="task-pagination"><Button variant="outline" size="sm" disabled={Number(taskData.page || taskPage) <= 1} onClick={()=>setTaskPage(x=>Math.max(1,x-1))}><ChevronLeft />上一页</Button><span>第 {Number(taskData.page || taskPage)} / {Number(taskData.pages)} 页</span><Button variant="outline" size="sm" disabled={Number(taskData.page || taskPage) >= Number(taskData.pages)} onClick={()=>setTaskPage(x=>x+1)}>下一页<ChevronRight /></Button></div>}
      </section>}
      {!detail && screen === "settings" && (() => {
        const tgLogged = !!integrations.tg_logged;
        const pan115Logged = !!integrations.transfer_115_configured;
        const enabledSites = ["re0","dian115","hdhaven","gying"].filter(x => channelStatus[x]?.enabled !== false);
        const sitesLogged = enabledSites.filter(x => channelStatus[x]?.logged).length;
        const cd2Label = cd2State === "connected" ? "已连接" : cd2State === "saved" ? "待测试" : "待填令牌";
        const ttdOn = !!ttd.connected;
        const groups = [
          { id: "ttd", label: "TTD", icon: Globe, title: "连接 TTD（可选）", status: ttdOn ? "已连接 · 自动同步" : "未连接 · 可选", ok: ttdOn, neutral: !ttdOn, keywords: "ttd 连接 同步 自动 配置", fields: [] as string[] },
          { id: "channel", label: "频道", icon: Send, title: "频道登录与监控", status: tgLogged ? (settings.enable_channel_monitor ? "已登录 · 监控中" : "已登录 · 监控已暂停") : "未登录 · 监控暂停", ok: tgLogged && !!settings.enable_channel_monitor, keywords: "频道 telegram tg 登录 监控 自动转存 订阅", fields: ["enable_channel_monitor","auto_transfer_enabled","monitor_channels"] },
          { id: "sites", label: "渠道", icon: Globe, title: "渠道登录与积分解锁", status: `${sitesLogged} 个已登录${enabledSites.length < 4 ? ` · ${4 - enabledSites.length} 个已停用` : ""}`, ok: sitesLogged === enabledSites.length, keywords: "re0 dian115 hdhaven gying 观影 渠道 登录 积分 解锁", fields: [] as string[] },
          { id: "emby", label: "Emby", icon: MonitorPlay, title: "Emby 连接", status: ttdOn ? "来自 TTD · 自动同步" : integrations.emby_configured ? (conn.emby_user_id ? "已配置 · 缺集检测" : "已配置 · 缺集按首个用户") : "未配置", ok: !!integrations.emby_configured, keywords: "emby 缺集 媒体库 入库 地址 密钥 用户", fields: [] as string[] },
          { id: "tmdb", label: "TMDB", icon: Film, title: "TMDB 连接", status: ttdOn ? "来自 TTD · 自动同步" : integrations.tmdb_configured ? "已配置 · 探索/匹配" : "未配置", ok: !!integrations.tmdb_configured, keywords: "tmdb 密钥 api 地址 图片 语言 地区 自动匹配", fields: ["tmdb_auto_match_enabled"] },
          { id: "pan115", label: "115 网盘", icon: HardDrive, title: "115 网盘", status: !pan115Logged ? "未登录 · 同盘转存停用" : cd2State === "connected" ? "同盘转存 + 本地上传" : `115 已登录 · CD2 ${cd2Label}`, ok: pan115Logged && cd2State === "connected", keywords: "115 网盘 cookie 扫码 同盘转存 cd2 令牌 上传 目录", fields: ["cd2_upload_dir"] },
          { id: "gopeed", label: "Gopeed", icon: Download, title: "Gopeed 连接和设置", status: integrations.gopeed_configured ? "已配置" : "未配置", ok: !!integrations.gopeed_configured, keywords: "gopeed 下载 上传 并发 夸克", fields: ["max_downloads","max_uploads"] },
          { id: "general", label: "通用", icon: Wrench, title: "通用", status: `磁盘预留 ${settings.disk_reserve_gb ?? 20} GB`, ok: true, keywords: "通用 磁盘 预留 ai 识别 预算 上限 暂停 报错 超时 批量 间隔 重试 聚合 账号 密码 视界登录", fields: ["disk_reserve_gb","ai_identification_enabled","ai_api_base_url","ai_api_key","ai_model",...AI_FIELDS.map(([key]) => key)] },
        ];
        const dirty = (g: typeof groups[number]) => g.fields.some(f => JSON.stringify(settings[f] ?? "") !== JSON.stringify(savedSnapshot[f] ?? ""))
          || (g.id === "sites" && Number(credentials.max_unlock_points ?? 0) !== Number(savedSnapshot.max_unlock_points ?? 0))
          || (g.id === "pan115" && !!tokenDraft.trim())
          || ((g.id === "emby" || g.id === "tmdb") && JSON.stringify(conn) !== JSON.stringify(connSaved));
        const q = settingsQuery.trim().toLowerCase();
        const visible = q ? groups.filter(g => (g.label + g.title + g.keywords).toLowerCase().includes(q)) : groups;
        const active = visible.find(g => g.id === settingsGroup) || visible[0];
        const pending = groups.filter(g => !g.ok && !(g as {neutral?: boolean}).neutral); const counted = groups.filter(g => !(g as {neutral?: boolean}).neutral); const reminder = (!pan115Logged && pending.find(g=>g.id==="pan115")) || pending[0];
        return <form className="mx-auto w-full max-w-6xl space-y-3 settings-screen" onSubmit={saveSettings}>
        <header className="section-page-heading"><div><p className="eyebrow">PREFERENCES</p><h1>设置</h1><p>连接服务、管理频道行为并调整任务运行规则。</p></div></header>
        {settingsError && <InlineMessage text={settingsError} retry={()=>void loadSettings()} />}
        <div className="settings-overview">
          <div>{pending.length ? <><b>{counted.length - pending.length} 正常</b><span>{pending.length} 待处理</span></> : <b>全部正常</b>}</div>
          <label className="ml-auto flex w-full items-center gap-2 text-muted-foreground sm:w-[280px]"><Search /><Input value={settingsQuery} onChange={e=>setSettingsQuery(e.target.value)} placeholder="搜设置：缺集、令牌、磁盘…" aria-label="搜索设置" /></label>
        </div>
        {pending.length > 0 && <button type="button" className="flex w-full items-center gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-left text-sm text-amber-200" onClick={()=>setSettingsGroup(reminder.id)}><TriangleAlert /><span>{reminder.id === "pan115" && !pan115Logged ? "115 还没登录，115 分享没法同盘转存，只能先下载再经 CD2 上传，点这里处理" : reminder.id === "pan115" ? "115 已登录，但 CD2 还没测过连接，本地上传可能用不了，点这里进 115 网盘组测一下" : `${reminder.title}：${reminder.status}，点这里处理`}</span><ChevronRight /></button>}
        <div className="settings-layout">
          <nav className="settings-nav" aria-label="设置分组">
            {visible.map(g => { const Icon = g.icon; return <button type="button" key={g.id} className={`relative flex flex-col items-center gap-1 rounded-lg px-2 py-2 text-center transition-colors lg:flex-row lg:gap-2.5 lg:px-3 lg:py-2.5 lg:text-left ${active?.id === g.id ? "bg-amber-500/15 text-amber-200" : "text-foreground hover:bg-accent"}`} aria-current={active?.id === g.id ? "true" : undefined} onClick={()=>setSettingsGroup(g.id)}><Icon /><span className="flex min-w-0 flex-1 flex-col"><b>{g.label}</b><small>{g.status}</small></span><i className={(g as {neutral?: boolean}).neutral ? "dot neutral" : g.ok ? "dot ok" : "dot warn"} />{dirty(g) && <i className="dot dirty" title="未保存" />}</button>; })}
            {!visible.length && <p className="settings-help">没有匹配的设置分组。</p>}
          </nav>
          <div className="settings-panel">
          {active?.id === "ttd" && <SettingsSection n="01" title="连接 TTD（可选）" note="可选。不连也能独立运行，各组在本地填；连上后自动同步 TMDB、Emby、115 Cookie、TG API。">
            {ttdOn && <div className="route-badges"><span className="route-badge on">已连接 TTD</span>{(ttd.synced || []).map((x: string) => <span key={x} className="route-badge on">{x} 已同步</span>)}</div>}
            {ttdOn && <p className="settings-help">上次同步：{ttd.last_sync_at ? new Date(ttd.last_sync_at).toLocaleString("zh-CN") : "—"}{ttd.last_error ? ` · 上次自动同步失败：${ttd.last_error}` : ""}。每 6 小时自动同步一次。</p>}
            <label className="setting-label">TTD 地址<small>默认内网地址，可改</small><Input value={ttdDraft.base_url || ""} onChange={e=>setTtdDraft({...ttdDraft,base_url:e.target.value})} placeholder="http://ttd:12366" disabled={ttdOn} /></label>
            <div className="setting-grid"><label className="setting-label">用户名<Input autoComplete="username" value={ttdDraft.username || ""} onChange={e=>setTtdDraft({...ttdDraft,username:e.target.value})} disabled={ttdOn} /></label>
            <label className="setting-label">密码<Input type={"pass"+"word"} autoComplete={"current-"+"pass"+"word"} value={ttdDraft.password || ""} onChange={e=>setTtdDraft({...ttdDraft,password:e.target.value})} placeholder={ttdOn ? "已保存 · 不回显" : ""} disabled={ttdOn} /></label></div>
            <div className="inline-actions">{!ttdOn && <Button type="button" disabled={ttdBusy || !ttdDraft.base_url || !ttdDraft.username || !ttdDraft.password} onClick={()=>void connectTtd()}>{ttdBusy&&<LoaderCircle className="animate-spin" />}连接并同步</Button>}{ttdOn && <><Button type="button" disabled={ttdBusy} onClick={()=>void resyncTtd()}>{ttdBusy&&<LoaderCircle className="animate-spin" />}立即重新同步</Button><Button type="button" variant="outline" disabled={ttdBusy} onClick={()=>void disconnectTtd()}>断开连接</Button></>}</div>
            <p className="settings-help">不同步：渠道登录、CD2、Gopeed。TG 登录态不能同步，频道登录仍要在视界完成一次。</p><p className="settings-help">断开后保留已同步的本地副本，各组字段恢复可改。</p>
          </SettingsSection>}
          {active?.id === "channel" && <SettingsSection n="02" title="频道登录与监控" note="Telegram 账号登录后同步频道消息；只转已订阅的 TMDB 编号。">
            <button type="button" className="channel-login-row" onClick={()=>{setTgModal(true); if(tgStep===0) setTgStep(3);}}><span><b>Telegram 账号</b><small>{tgLogged ? "已登录，点这里管理登录" : "未登录，点这里登录（手机号 → 验证码）"}</small></span><span className={tgLogged?"login-state on":"login-state"}>{tgLogged?"已登录":"去登录"}</span></button>
            <div className="setting-line"><div><b>启用频道监控</b><small>{tgLogged ? "按视界自己的 TG 登录同步" : "未登录 Telegram，监控暂停"}</small></div><Switch checked={!!settings.enable_channel_monitor} onCheckedChange={v=>setSettings({...settings,enable_channel_monitor:v})} /></div>
            <div className="setting-line"><div><b>视界自动转存</b><small>命中订阅且 Emby 标记缺集后进入 Horizon 转存队列</small></div><Switch checked={settings.auto_transfer_enabled !== false} onCheckedChange={v=>setSettings({...settings,auto_transfer_enabled:v})} /></div>
            <label className="setting-label">监控频道（每行一个）<Textarea rows={4} value={settings.monitor_channels || ""} onChange={e=>setSettings({...settings,monitor_channels:e.target.value})} /></label>
            <div className="setting-line"><div><b>自动转存规则</b><small>只转已订阅的 TMDB 编号，没订阅、没匹配上编号的一律不转。</small></div><Button type="button" variant="outline" onClick={()=>{setScreen("explore");setExploreTab("subscribed");}}>去已订阅</Button></div>
          </SettingsSection>}
          {active?.id === "sites" && <SettingsSection n="03" title="渠道登录与积分解锁" note="点渠道弹窗登录验证，右侧开关可停用渠道（停用后不搜索、不报错，凭据保留），默认不花积分。">{([[ "re0","Re0","re0_username"],["dian115","dian115","dian115_email"],["hdhaven","hdhaven","hdhaven_username"],["gying","观影 GYING","gying_username"]] as [string,string,string][]).map(([site,label,acctKey])=>{const st=channelStatus[site]||{};const enabled=st.enabled!==false;const logged=!!st.logged;const account=st.account||channelAccounts[site]||credentials[acctKey]||"";const parts=[account, st.points!=null?`积分 ${st.points}`:"", st.level||"", logged?"已登录":""].filter(Boolean);const sub=!enabled?"已停用，不搜索、不报错，凭据保留":logged?parts.join(" · "):(st.error||"未登录，点这里登录");return <div key={site} className={`channel-login-row${enabled?"":" disabled"}`}><button type="button" className="channel-login-main" onClick={()=>{setLoginSite(site);setLoginDraft({});setChannelLoginError("");}}><span><b>{label}</b><small>{sub}</small></span>{enabled&&!logged&&<span className="login-state">去登录</span>}<ChevronRight className="channel-row-chevron" /></button><button type="button" role="switch" aria-checked={enabled} aria-label={`${label} 渠道开关`} className={`channel-switch${enabled?" on":""}`} onClick={()=>void toggleChannelEnabled(site,!enabled)}><i /></button></div>;})}<label className="setting-label">单条付费解锁积分上限<Input type="number" min="0" value={credentials.max_unlock_points ?? 0} onChange={e=>setCredentials({...credentials,max_unlock_points:Math.max(0,Number(e.target.value))})} /><small>默认 0；手动点转存并确认积分时不受此上限限制，自动转存受限。</small></label></SettingsSection>}
          {active?.id === "emby" && <SettingsSection n="04" title="Emby 连接" note={ttdOn ? "来自 TTD · 自动同步，字段已锁定，断开 TTD 后可改。缺集检测靠它。" : "在这里就能改，不用回 TTD。缺集检测靠它。"}>
            <div className="setting-grid"><label className="setting-label">Emby 地址<Input value={conn.emby_host || ""} onChange={e=>setConn({...conn,emby_host:e.target.value})} disabled={ttdOn} placeholder="http://embyserver:8096" /></label>
            <label className="setting-label">Emby 用户 ID<Input value={conn.emby_user_id || ""} onChange={e=>setConn({...conn,emby_user_id:e.target.value})} disabled={ttdOn} placeholder="留空按首个用户算缺集" /></label></div>
            <label className="setting-label">API Key<Input type={"pass"+"word"} autoComplete={"new-"+"pass"+"word"} value={conn.emby_api_key || ""} onChange={e=>setConn({...conn,emby_api_key:e.target.value})} disabled={ttdOn} placeholder={conn.emby_api_key_configured ? "已设置 · 留空不修改" : "尚未设置"} /><small>明文不会回显，留空保存不会冲掉已设置的密钥。</small></label>
            <div className="inline-actions"><Button type="button" variant="outline" disabled={!!connTesting} onClick={()=>void testConnection("emby")}>{connTesting==="emby"&&<LoaderCircle className="animate-spin" />}测试连接</Button></div>
          </SettingsSection>}
          {active?.id === "tmdb" && <SettingsSection n="05" title="TMDB 连接" note={ttdOn ? "来自 TTD · 自动同步，密钥和地址已锁定，语言/地区可改。探索、详情、频道匹配靠它。" : "在这里就能改，不用回 TTD。探索、详情、频道匹配靠它。"}>
            <label className="setting-label">API Key<Input type={"pass"+"word"} autoComplete={"new-"+"pass"+"word"} value={conn.tmdb_api_key || ""} onChange={e=>setConn({...conn,tmdb_api_key:e.target.value})} disabled={ttdOn} placeholder={conn.tmdb_api_key_configured ? "已设置 · 留空不修改" : "尚未设置"} /><small>明文不会回显，留空保存不会冲掉已设置的密钥。</small></label>
            <div className="setting-grid"><label className="setting-label">API 地址<Input value={conn.tmdb_api_base_url || ""} onChange={e=>setConn({...conn,tmdb_api_base_url:e.target.value})} disabled={ttdOn} placeholder="https://api.themoviedb.org/3" /></label>
            <label className="setting-label">图片地址<Input value={conn.tmdb_image_base_url || ""} onChange={e=>setConn({...conn,tmdb_image_base_url:e.target.value})} disabled={ttdOn} placeholder="https://image.tmdb.org/t/p" /></label>
            <label className="setting-label">语言<Input value={conn.tmdb_language || ""} onChange={e=>setConn({...conn,tmdb_language:e.target.value})} placeholder="zh-CN" /></label>
            <label className="setting-label">地区<Input value={conn.tmdb_region || ""} onChange={e=>setConn({...conn,tmdb_region:e.target.value})} placeholder="CN" /></label></div>
            <div className="setting-line"><div><b>频道消息自动匹配</b><small>新频道消息自动匹配 TMDB 编号；关掉后只手动绑定</small></div><Switch checked={settings.tmdb_auto_match_enabled !== false} onCheckedChange={v=>setSettings({...settings,tmdb_auto_match_enabled:v})} /></div>
            <div className="inline-actions"><Button type="button" variant="outline" disabled={!!connTesting} onClick={()=>void testConnection("tmdb")}>{connTesting==="tmdb"&&<LoaderCircle className="animate-spin" />}测试连接</Button></div>
          </SettingsSection>}
          {active?.id === "pan115" && <SettingsSection n="06" title="115 网盘" note="两条路共用一个目标目录：115 登录管同盘转存，CD2 只管本地上传。">
            <button type="button" className="channel-login-row" onClick={()=>{setPan115Modal(true);setCookie115Error("");}}><span><b>115 账号登录</b><small>{pan115Logged ? (ttdOn ? "已登录（Cookie 来自 TTD 自动同步），115 分享可同盘转存" : "已登录，115 分享可同盘转存") : "未登录，115 分享没法同盘转存"}</small></span><span className={pan115Logged?"login-state on":"login-state"}>{pan115Logged?"已登录":"去登录"}</span></button>
            <div className="route-badges"><span className={pan115Logged?"route-badge on":"route-badge"}>同盘转存 · {pan115Logged?"已启用":"待登录"}</span><span className={cd2State==="connected"?"route-badge on":"route-badge"}>CD2 本地上传 · {cd2Label}</span></div>
            <label className="setting-label">CD2 API 令牌<Input type={"pass" + "word"} autoComplete={"new-" + "pass" + "word"} value={tokenDraft} onChange={e=>setTokenDraft(e.target.value)} placeholder={tokenSet?"已设置 · 输入新令牌可替换":"尚未设置"} /><small>{tokenSet?"已设置，明文不会回显。令牌只用于读取 CD2 上传进度。":"令牌只用于读取 CD2 上传进度，保存在服务器文件中。"}</small></label>
            <div className="inline-actions"><Button type="button" onClick={()=>void saveToken()} disabled={!tokenDraft.trim()}>保存令牌</Button><Button type="button" variant="outline" onClick={()=>void testCd2()} disabled={!tokenSet}>测试连接</Button>{tokenSet&&<Button type="button" variant="outline" onClick={()=>void clearToken()}>清除令牌</Button>}</div>
            <label className="setting-label">目标目录（两条路共用）<Input value={settings.cd2_upload_dir || ""} onChange={e=>setSettings({...settings,cd2_upload_dir:e.target.value})} placeholder="输入目标目录" /><small>同盘转存和 CD2 本地上传都进这个目录。</small></label>
          </SettingsSection>}
          {active?.id === "gopeed" && <SettingsSection n="07" title="Gopeed 连接和设置" note="夸克等分享先经 Gopeed 下载到本地，再上传 115。"><StatusLine label="连接状态" value={integrations.gopeed_configured ? "已配置" : "未配置"} /><div className="setting-grid"><NumberSetting label="最大下载数" value={settings.max_downloads} set={v=>setSettings({...settings,max_downloads:v})} /><NumberSetting label="最大上传数" value={settings.max_uploads} set={v=>setSettings({...settings,max_uploads:v})} /></div></SettingsSection>}
          {active?.id === "general" && <SettingsSection n="08" title="通用" note="磁盘预留、AI 辅助识别和视界登录账号。">
            <NumberSetting label="磁盘预留空间（GB）" value={settings.disk_reserve_gb} set={v=>setSettings({...settings,disk_reserve_gb:v})} />
            <div className="setting-line"><div><b>启用 AI 辅助识别</b><small>{settings.ai_identification_enabled ? "已开启：规则和 TMDB 匹配失败时调用 AI 辅助" : "已关闭：只靠规则和 TMDB 匹配"}</small></div><Switch checked={!!settings.ai_identification_enabled} onCheckedChange={v=>setSettings({...settings,ai_identification_enabled:v})} /></div>
            <p className="settings-help">北京时间零点重置。每批、重试和接口测试各计一次请求。</p>
            <div className="setting-grid">
              {AI_FIELDS.slice(0, 1).map(([key, label, , min, max]) => <label className="setting-label" key={key}>
                {label}
                <Input type="number" min={min} max={max} step={1} required value={settings[key]}
                  onChange={e => setSettings({...settings, [key]: e.target.value === "" ? "" : Number(e.target.value)})} />
                <small>每天最多调 AI 多少次，填 0 停用（{min} – {max}）</small>
              </label>)}
            </div>
            <details className="ai-advanced" open={q.includes("批量")}>
              <summary>高级调参（一般不用改）</summary>
              <div className="setting-grid">
                {AI_FIELDS.slice(1).map(([key, label, , min, max]) => <label className="setting-label" key={key}>
                  {label}
                  <Input type="number" min={min} max={max} step={1} required value={settings[key]}
                    onChange={e => setSettings({...settings, [key]: e.target.value === "" ? "" : Number(e.target.value)})} />
                  <small>{AI_FIELD_HINTS[key]}（{min} – {max}）</small>
                </label>)}
              </div>
            </details>
            {aiError && <span role="alert">{aiError}</span>}
            <div className="setting-grid"><label className="setting-label">AI 接口地址<Input value={settings.ai_api_base_url || ""} onChange={e=>setSettings({...settings,ai_api_base_url:e.target.value})} placeholder="https://api.example.com/v1" /></label><label className="setting-label">AI 模型名<Input value={settings.ai_model || ""} onChange={e=>setSettings({...settings,ai_model:e.target.value})} placeholder="模型名称" /></label></div>
            <label className="setting-label">AI API Key<Input type={"pass" + "word"} autoComplete={"new-" + "pass" + "word"} value={settings.ai_api_key || ""} onChange={e=>setSettings({...settings,ai_api_key:e.target.value})} placeholder={settings.ai_api_key_configured ? "已保存 · 输入新密钥可替换" : "输入 API Key"} /><small>{settings.ai_api_key_configured ? "已配置，密钥不会回显。留空会保留现有密钥。" : "密钥仅保存在服务端。"}</small></label>
            <Button type="button" variant="outline" disabled={aiTesting || !!aiError || !settings.ai_identification_enabled || !settings.ai_daily_request_budget} onClick={()=>void testAiSettings()}>{aiTesting&&<LoaderCircle className="animate-spin"/>}测试 AI 接口</Button>
            <label className="setting-label">视界登录用户名<Input autoComplete="username" value={authDraft.username || ""} onChange={e=>setAuthDraft({...authDraft,username:e.target.value})} /></label>
            <div className="setting-grid"><label className="setting-label">当前密码<Input type={"pass"+"word"} autoComplete={"current-"+"pass"+"word"} value={authDraft.current_password || ""} onChange={e=>setAuthDraft({...authDraft,current_password:e.target.value})} placeholder="改账号密码需验证当前密码" /></label><label className="setting-label">新密码（不改留空）<Input type={"pass"+"word"} autoComplete={"new-"+"pass"+"word"} value={authDraft.new_password || ""} onChange={e=>setAuthDraft({...authDraft,new_password:e.target.value})} placeholder="至少 6 位" /></label></div>
            <Button type="button" variant="outline" disabled={!authDraft.username || !authDraft.current_password} onClick={()=>void saveAdminAuth()}>保存视界账号</Button>
          </SettingsSection>}
          <div className="settings-save"><span className="settings-help">保存各组本地设置；连接、登录类操作在各组内单独完成</span><Button disabled={busy||!settingsLoaded||!!aiError}>{busy&&<LoaderCircle className="animate-spin" />}保存设置</Button></div>
          </div>
        </div>
      </form>;
      })()}
    </AppShell>
    {loginSite && <div className="modal-backdrop" onClick={()=>!loginBusy&&setLoginSite("")}><div className="message-modal login-modal" role="dialog" aria-modal="true" onClick={e=>e.stopPropagation()}><button type="button" className="modal-close" aria-label="关闭" onClick={()=>setLoginSite("")}><X /></button><h2>{loginSite} 登录</h2><p className="settings-help">{loginSite==="gying"?"填观影账号密码登录验证，登录态保存在视界；被要求验证码时可改填 Cookie。":loginSite==="hdhaven"?"填用户名密码自动登录验证；过不了人机验证时改填 Cookie。":loginSite==="dian115"?"填邮箱密码登录验证。":"填用户名密码登录验证；登录不了可改填 Cookie。"}</p>{channelLoginError&&<p className="login-error">{channelLoginError}</p>}{((loginSite==="dian115"?[["dian115_email","邮箱",0],["dian115_password","密码",1],["dian115_cookie","Cookie（可选）",1]]:loginSite==="gying"?[["gying_username","用户名/邮箱",0],["gying_password","密码",1],["gying_cookie","Cookie（可选）",1]]:loginSite==="hdhaven"?[["hdhaven_username","用户名",0],["hdhaven_password","密码",1],["hdhaven_cookie","Cookie（可选）",1]]:[["re0_username","用户名",0],["re0_password","密码",1],["re0_cookie","Cookie（可选）",1]]) as [string,string,number][]).map(([key,label,secret])=><label className="setting-label" key={key}>{label}<Input type={secret?"pass"+"word":"text"} autoComplete="off" value={loginDraft[key]||""} placeholder={credentials[key]||(credentials[key+"_configured"]?"已设置 · 输入可替换":"")} onChange={e=>setLoginDraft({...loginDraft,[key]:e.target.value})} /></label>)}<div className="inline-actions login-actions"><Button type="button" variant="outline" onClick={()=>void logoutChannel(loginSite)}>退出登录</Button><Button type="button" variant="outline" onClick={()=>setLoginSite("")}>取消</Button><Button type="button" disabled={loginBusy} onClick={()=>void submitChannelLogin()}>{loginBusy&&<LoaderCircle className="animate-spin" />}登录并验证</Button></div></div></div>}
    {tgModal && <div className="modal-backdrop" onClick={()=>setTgModal(false)}><div className="message-modal login-modal" role="dialog" aria-modal="true" aria-label="Telegram 登录" onClick={e=>e.stopPropagation()}><button type="button" className="modal-close" aria-label="关闭" onClick={()=>setTgModal(false)}><X /></button><h2>Telegram 登录</h2>
      <div className="login-steps"><span className={tgStep===3?"on":""}>1 手机号</span><span className={tgStep===1?"on":""}>2 验证码</span><span className={tgStep===2?"on":""}>3 两步验证</span></div>
      {tgStep===3 && <><label className="setting-label">手机号（带区号）<Input value={tgDraft.phone||""} onChange={e=>setTgDraft({...tgDraft,phone:e.target.value})} placeholder="+86..." /></label><label className="setting-label">TG API ID<Input value={tgDraft.api_id||""} onChange={e=>setTgDraft({...tgDraft,api_id:e.target.value})} placeholder="已配置可留空" /></label><label className="setting-label">TG API Hash<Input type={"pass"+"word"} value={tgDraft.api_hash||""} onChange={e=>setTgDraft({...tgDraft,api_hash:e.target.value})} placeholder="已配置可留空" /></label></>}
      {tgStep===1 && <label className="setting-label">验证码<Input inputMode="numeric" value={tgDraft.code||""} onChange={e=>setTgDraft({...tgDraft,code:e.target.value})} placeholder="Telegram 发来的验证码" /></label>}
      {tgStep===2 && <label className="setting-label">两步验证密码<Input type={"pass"+"word"} value={tgDraft.password||""} onChange={e=>setTgDraft({...tgDraft,password:e.target.value})} placeholder="开了两步验证才填" /></label>}
      <div className="inline-actions login-actions">
        {!!integrations.tg_logged && <Button type="button" variant="outline" onClick={()=>void logoutTg()}>退出登录</Button>}
        <Button type="button" variant="outline" onClick={()=>setTgModal(false)}>取消</Button>
        {tgStep===1 && <Button type="button" variant="outline" disabled={tgResend>0} onClick={()=>void tgLoginStart()}>{tgResend>0?`重发（${tgResend}s）`:"重发验证码"}</Button>}
        {tgStep===3 ? <Button type="button" disabled={!tgDraft.phone} onClick={()=>void tgLoginStart()}>发送验证码</Button> : <Button type="button" onClick={()=>void tgLoginVerify()}>登录并验证</Button>}
      </div></div></div>}
    {pan115Modal && <div className="modal-backdrop" onClick={()=>setPan115Modal(false)}><div className="message-modal login-modal" role="dialog" aria-modal="true" aria-label="115 登录" onClick={e=>e.stopPropagation()}><button type="button" className="modal-close" aria-label="关闭" onClick={()=>setPan115Modal(false)}><X /></button><h2>115 登录</h2>
      <p className="settings-help">登录后 115 分享可同盘转存；CD2 只负责本地文件上传。</p>
      <div className="login-steps"><button type="button" className={pan115Tab==="qr"?"on":""} onClick={()=>setPan115Tab("qr")}>扫码登录</button><button type="button" className={pan115Tab==="cookie"?"on":""} onClick={()=>setPan115Tab("cookie")}>粘贴 Cookie</button></div>
      {cookie115Error && <p className="login-error">{cookie115Error}</p>}
      {pan115Tab==="qr" ? <div className="qr115-box">{qr115 ? <><img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} src={qr115.image} alt="115 登录二维码" /><small>用 115 App 扫码确认</small></> : <Button type="button" onClick={()=>void start115Qr()}>生成二维码</Button>}</div>
      : <label className="setting-label">115 Cookie<Textarea rows={4} value={cookie115Draft} onChange={e=>setCookie115Draft(e.target.value)} placeholder="粘贴 Cookie，需包含 UID 和 CID/SEID" /></label>}
      <div className="inline-actions login-actions">
        {!!integrations.transfer_115_configured && <Button type="button" variant="outline" onClick={()=>void logout115()}>退出登录</Button>}
        <Button type="button" variant="outline" onClick={()=>setPan115Modal(false)}>取消</Button>
        {pan115Tab==="cookie" && <Button type="button" disabled={!cookie115Draft.trim()} onClick={()=>void save115Cookie()}>登录并验证</Button>}
      </div></div></div>}
  </>;
}
const RESOURCE_CHANNELS = ["Telegram", "Re0", "dian115", "hdhaven"];
function resourceChannel(resource: Row) {
  const source = String(resource.source || resource.source_name || resource.channel_type || resource.link_type || "").toLowerCase();
  if (source.includes("dian115")) return "dian115";
  if (source.includes("hdhaven")) return "hdhaven";
  if (source.includes("gying")) return "gying";
  if (source.includes("re0") || source.includes("hdhive")) return "Re0";
  return "Telegram";
}
function ResourceList({ resources, transferStates, onTransfer, re0Connected = false, re0Loading = false, re0Error = "" }: { resources: Row[]; transferStates: Record<string, string>; onTransfer: (resource: Row) => void; re0Connected?: boolean; re0Loading?: boolean; re0Error?: string }) {
  const [selected, setSelected] = useState("Telegram");
  const [visibleCount, setVisibleCount] = useState(10);
  const counts = Object.fromEntries(RESOURCE_CHANNELS.map(name => [name, resources.filter(resource => resourceChannel(resource) === name).length]));
  const visible = resources.filter(resource => resourceChannel(resource) === selected).slice(0, visibleCount);
  return <div className="resource-panel">
    <div className="resource-source-tabs" role="tablist" aria-label="资源渠道">{RESOURCE_CHANNELS.map(name => <button type="button" role="tab" aria-selected={selected===name} className={selected===name?"active":""} key={name} onClick={()=>{setSelected(name);setVisibleCount(10);}}>{name}<span>{counts[name] ? counts[name] : name === "Telegram" || (name === "Re0" && re0Connected) ? "0" : "未接入"}</span></button>)}</div>
    {counts[selected] ? <div className="resource-list">{visible.map((resource, index) => { const metadata = [resource.episode_range, resource.size ? size(resource.size) : "", resource.points != null ? `${resource.points} 积分${resource.unlocked ? " · 已解锁" : ""}` : resource.cost_points != null ? `${resource.cost_points} 积分${resource.unlocked ? " · 已解锁" : ""}` : ""].filter(Boolean).join(" · "); const key = `${resourceChannel(resource)}:${resource.channel_id || resource.message_id || resource.id || resource.candidate_item_id || resource.slug || index}`; return <article className="resource-row" key={key}><div className="resource-row-copy"><b>{resource.title || resource.matched_title || "未命名资源"}</b><span>{resource.channel_title || resource.channel_id || selected}{resource.date ? ` · ${formatMessageTime(resource.date)}` : ""}{metadata ? ` · ${metadata}` : ""}</span></div><Button className="resource-transfer" size="sm" disabled={["processing", "queued", "invalid"].includes(transferStates[key])} onClick={() => void onTransfer(resource)}>{transferStates[key] === "processing" ? "处理中" : transferStates[key] === "queued" ? "已入队" : transferStates[key] === "invalid" ? "已失效" : "转存"}</Button></article>; })}{resources.filter(resource=>resourceChannel(resource)===selected).length>visibleCount && <Button className="resource-load-more" variant="outline" size="sm" onClick={()=>setVisibleCount(count=>count+10)}>加载更多（剩余 {resources.filter(resource=>resourceChannel(resource)===selected).length-visibleCount} 条）</Button>}</div> : selected === "Re0" && re0Connected && re0Loading ? <p className="resource-not-connected">正在搜索 Re0 资源…</p> : selected === "Re0" && re0Error ? <p className="resource-not-connected" role="status">Re0 搜索失败：{re0Error}</p> : <p className="resource-not-connected">{selected === "Re0" && re0Connected ? "暂无可用 Re0 资源" : `${selected} 渠道尚未接入`}</p>}
  </div>;
}

function normalize(value: unknown) { return String(value||"").normalize("NFKC").toLowerCase().replace(/[\p{P}\p{S}\p{Z}\s_]+/gu, ""); }
function extractYear(value: unknown) { const match = String(value || "").match(/(?:19|20)\d{2}/); return match?.[0] || ""; }
function channelProcessBadge(item: Row, subscribed: boolean, transferState?: string) {
  if (!item.tmdb_id) return item.match_status === "needs_confirmation"
    ? { kind: "confirm", label: "待确认", icon: <TriangleAlert /> }
    : { kind: "unmatched", label: "未匹配 TMDB", icon: <TriangleAlert /> };
  if (item.ignored) return { kind: "ignored", label: "已忽略", icon: <X /> };
  if (transferState === "processing" || item.task_state === "queued") return { kind: "queued", label: "已进队列", icon: <Clock3 /> };
  if (transferState === "queued") return { kind: "queued", label: "已进队列", icon: <Clock3 /> };
  if (transferState === "invalid") return { kind: "failed", label: "链接失效", icon: <CircleAlert /> };
  if (item.task_state === "done") return { kind: "done", label: "已完成", icon: <Check /> };
  if (item.task_state === "failed") return { kind: "failed", label: "失败", icon: <CircleAlert /> };
  if (subscribed) return { kind: "auto", label: "等自动转", icon: <Heart fill="currentColor" /> };
  return { kind: "pending", label: "待转存", icon: <Download /> };
}
function formatMatchedLabel(item: Row) { const title = String(item.matched_title || ""); if (!title) return ""; const year = String(item.matched_year || extractYear(item.title) || ""); return year && !title.includes(year) ? `${title}（${year}）` : title; }
function regionCode(value: string) { return ({"中国":"CN","美国":"US","日本":"JP","韩国":"KR","英国":"GB","法国":"FR"} as Record<string,string>)[value] || ""; }
function formatMessageTime(value: unknown) { if (!value) return "时间未知"; const date=new Date(String(value).replace(" ","T")); return Number.isNaN(date.getTime())?"时间未知":date.toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"}); }
function countText(value: unknown) { const n = Number(value || 0); return n >= 10000 ? `${(n / 10000).toFixed(1)}万` : String(n); }
function groupMessagesByDay(items: Row[]): [string, Row[]][] {
  const today = new Date(); const yesterday = new Date(today); yesterday.setDate(today.getDate() - 1);
  const keyOf = (d: Date) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
  const groups = new Map<string, Row[]>();
  for (const item of items) {
    const date = new Date(String(item.date || "").replace(" ", "T"));
    const label = Number.isNaN(date.getTime()) ? "更早" : keyOf(date) === keyOf(today) ? "今天" : keyOf(date) === keyOf(yesterday) ? "昨天" : "更早";
    groups.set(label, [...(groups.get(label) || []), item]);
  }
  return ["今天", "昨天", "更早"].filter(label => groups.has(label)).map(label => [label, groups.get(label)!]);
}
function InlineMessage({text,retry}:{text:string;retry:()=>void}) { return <div className="inline-error" role="alert"><CircleAlert /><span>{text}</span><button onClick={retry}>重试</button></div>; }
function EmptyState({title,detail}:{title:string;detail:string}) { return <div className="empty-state"><Film /><b>{title}</b><p>{detail}</p></div>; }
function SettingsSection({n,title,note,children}:{n:string;title:string;note?:string;children:React.ReactNode}) { return <section className="settings-section"><header><span>{n}</span><div><h2>{title}</h2>{note&&<p>{note}</p>}</div></header><div className="settings-body">{children}</div></section>; }
function StatusLine({label,value}:{label:string;value:string}) { return <div className="status-line"><span>{label}</span><b>{value}</b></div>; }
function NumberSetting({label,value,set}:{label:string;value:unknown;set:(x:number)=>void}) { return <label className="setting-label">{label}<Input type="number" min="0" value={Number(value ?? 0)} onChange={e=>set(Math.max(0,Number(e.target.value)))} /></label>; }

function renderTaskRows(rows:Row[], expanded:string, setExpanded:(x:string)=>void, busy:boolean, onAction:(a:string,ids?:string[],c?:boolean)=>Promise<void>, group:TaskGroup="download", maxDownloads=5, maxUploads=5) {
  // 后端已按展示单元分页:进行中每集一行,排队整剧一个 group 单元。
  const queuedCount=rows.reduce((a,u)=>a+(u._unit==="group"?Number(u.count||0):u._queued?1:0),0);
  const runningCount=rows.filter(u=>u._unit!=="group"&&!u._queued).length;
  const runningLabel=group==="upload"?"正在上传":group==="failed"?"失败":"正在下载";
  const slots=group==="upload"?maxUploads:maxDownloads;
  const queuedLabel=group==="upload"?"等待上传":"排队中";
  let queuedHeaderShown=false;
  return <>
    {runningCount>0 && <div className="task-section-head"><b>{runningLabel}</b>{group!=="failed"&&<span>{runningCount} / {slots} 槽位{group==="upload"?" · 到 115":""}</span>}{group==="failed"&&<><span>{runningCount} 条 · 不自动重试</span><span className="task-sec-spacer"/><button type="button" className="task-sec-act" disabled={busy} onClick={()=>void onAction("retry",rows.filter(u=>u._unit!=="group").map(u=>String(u.task_id||u.gopeed_task_id||u.id)).filter(Boolean))}>全部重试</button></>}</div>}
    {/* Keep the mapped Fragment keyed so the section header and task row move as one list item. */}
    {rows.map((unit, index)=>{
      const rowKey=String(unit.key||unit.task_id||unit.gopeed_task_id||unit.id||`task-${index}`);
      const header=(unit._unit==="group"||unit._queued)&&!queuedHeaderShown?(queuedHeaderShown=true,<div className="task-section-head" key="queued-head"><b>{queuedLabel}</b><span>{queuedCount} 集 · 按剧折叠</span>{group==="download"&&<><span className="task-sec-spacer"/><button type="button" className="task-sec-act" disabled={busy} onClick={()=>{const ids=rows.flatMap(u=>u._unit==="group"?(u.items||[]).map((x:Row)=>String(x.gopeed_task_id||x.task_id||x.id)):[String(u.gopeed_task_id||u.task_id||u.id)]).filter(Boolean);if(window.confirm(`清空排队的 ${queuedCount} 集及关联的本地下载文件？`))void onAction("delete",ids,true);}}>清空排队</button></>}</div>):null;
      if(unit._unit!=="group") return <Fragment key={rowKey}>{header}<TaskCenterRow item={unit} busy={busy} onAction={onAction} /></Fragment>;
      const key=rowKey; const open=expanded===key;
      const items:Row[]=Array.isArray(unit.items)?unit.items:[];
      const ids=items.map(x=>String(x.gopeed_task_id||x.task_id||x.id)).filter(Boolean);
      const epCode=(x:Row)=>Number(x.season||0)>0?`S${String(x.season).padStart(2,"0")}E${String(x.episode).padStart(2,"0")}`:`E${Number(x.episode||0)||"?"}`;
      const seItems=items.filter(x=>Number(x.episode||0)>0);
      const epRange=seItems.length?(seItems.length===1?epCode(seItems[0]):`${epCode(seItems[0])}–${epCode(seItems[seItems.length-1])}`):"";
      const seasons=[...new Set(items.map(x=>Number(x.season||0)).filter(s=>s>0))].sort((a,b)=>a-b);
      const seasonLabel=seasons.length?(seasons.length===1?`S${String(seasons[0]).padStart(2,"0")}`:`S${String(seasons[0]).padStart(2,"0")}–S${String(seasons[seasons.length-1]).padStart(2,"0")}`):"";
      return <Fragment key={rowKey}>{header}<div className={`task-fold${open?" open":""}`}>
        <button type="button" className="task-fold-head" aria-expanded={open} onClick={()=>setExpanded(open?"":key)}>
          <span className="task-center-poster group-poster">{unit.poster_url?<img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} src={unit.poster_url} alt="" loading="lazy"/>:<Film/>}</span>
          <span className="task-fold-copy"><b>{unit.title||"未命名任务"}{unit.year?<em>{unit.year}</em>:null}{seasonLabel?<em className="task-fold-season">{seasonLabel}</em>:null}</b><small>{epRange?<strong>{epRange}</strong>:null}{epRange?" · ":""}{unit.count} 集{Number(unit.total_size)>0?` · 约 ${size(unit.total_size).replace(".0 "," ")}`:""}</small></span>
          <ChevronDown className={open?"rotated":""}/>
        </button>
        {open && <div className="task-fold-body">
          <div className="task-ep-chips">{items.slice(0,30).map(item=><span className="task-ep-chip" key={item.id||item.task_id||item.gopeed_task_id}>{epCode(item)}</span>)}{items.length>30 && <span className="task-ep-chip more">+{items.length-30} 集</span>}</div>
          <div className="task-fold-actions">
            <button type="button" disabled={busy} onClick={()=>void onAction("continue",ids)}>{group==="upload"?"优先上传":"优先下载"}</button>
            <button type="button" disabled={busy} onClick={()=>{if(window.confirm(`删除《${unit.title||"整组"}》排队的 ${unit.count} 集及关联的本地下载文件？`)) void onAction("delete",ids,true);}}>删除整组</button>
          </div>
        </div>}
      </div></Fragment>;
    })}
  </>;
}
function etaText(item:Row){const total=Number(item.total_size||item.size||0);const done=Number(item.transferred||item.downloaded||0);const speed=Number(item.speed||0);if(!Number.isFinite(speed)||speed<1||total<=done)return "";const sec=Math.round((total-done)/speed);if(sec>7*24*3600)return "剩余时间暂不可估";return sec<60?`剩约 ${sec} 秒`:sec<3600?`剩约 ${Math.ceil(sec/60)} 分钟`:sec<24*3600?`剩约 ${Math.ceil(sec/3600)} 小时`:`剩约 ${Math.ceil(sec/(24*3600))} 天`; }
const TaskCenterRow = memo(function TaskCenterRow({item,busy,onAction}:{item:Row;busy:boolean;onAction:(action:string,ids?:string[],confirmed?:boolean)=>Promise<void>}) {
  const status = String(item.status || "pending_download");
  const paused = status === "pause" || status === "paused";
  const active = status === "downloading" || status === "uploading" || paused;
  const failed = status === "failed";
  const uploading = status === "uploading" || status === "pending_upload";
  const progress = percent(item);
  const episode = Number(item.season || 0) > 0 && Number(item.episode || 0) > 0 ? `S${String(item.season).padStart(2, "0")}E${String(item.episode).padStart(2, "0")}` : "";
  const done = item._source === "CD2" || uploading ? Number(item.transferred || 0) : Number(item.downloaded || item.transferred || 0);
  const meta = failed
    ? [item.year, item._source].filter(Boolean).join(" · ")
    : uploading
      ? ["CD2 上传", item._source && item._source !== "CD2" ? item._source : ""].filter(Boolean).join(" · ")
      : [item.year, item._source].filter(Boolean).join(" · ");
  const del = () => { if (window.confirm(`删除「${item.title || item.name || "所选任务"}」及关联的本地下载文件？`)) void onAction("delete", [String(item.task_id || item.gopeed_task_id || item.id)], true); };
  return <article className={`task-center-row${failed ? " failed" : ""}${paused ? " paused" : ""}`}>
    <div className="task-center-poster">{item.poster_url ? <img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} src={item.poster_url} alt="" loading="lazy" /> : <Film aria-hidden="true" />}</div>
    <div className="task-center-main">
      <div className="task-row-head">
        <div className="task-center-title" title={item.title || "未命名任务"}>{item.title || "未命名任务"}{episode && <span className={`task-ep${uploading ? " up" : ""}${failed ? " fail" : ""}`}> {episode}</span>}</div>
        {active && <div className="task-pct">{progress}%</div>}
        {!failed && <div className="task-row-actions">
          {item.gopeed_task_id && status === "downloading" && <button type="button" className="task-mini-btn" disabled={busy} aria-label={`暂停${item.title || "下载"}`} onClick={()=>void onAction("pause",[String(item.gopeed_task_id)])}><Pause/></button>}
          {item.gopeed_task_id && (paused || status === "pending_download") && <button type="button" className="task-mini-btn" disabled={busy} aria-label={`启动${item.title || "下载"}`} onClick={()=>void onAction("continue",[String(item.gopeed_task_id)])}><Play/></button>}
          <button type="button" className="task-mini-btn danger" disabled={busy} aria-label={`删除${item.title || "任务"}`} onClick={del}><Trash2/></button>
        </div>}
      </div>
      <div className="task-center-meta">{meta || (failed ? "任务失败" : "—")}{active && etaText(item) ? ` · ${etaText(item)}` : ""}</div>
      {active && <>
        <div className={`task-bar${uploading ? " green" : ""}`}><i style={{width:`${progress}%`}}/></div>
        <div className="task-bar-meta"><span>{gbText(done)} / {gbText(item.total_size || item.size)} GB</span><span className={`task-speed${uploading ? " green" : ""}`}>{paused ? "已暂停" : `${uploading ? "↑" : "↓"} ${speedText(item.speed)}`}</span></div>
      </>}
      {(status === "pending_download" || status === "pending_reconciliation") && <div className="task-bar-meta"><span>{size(item.total_size || item.size)}</span><span>{String(item.wait_reason || (item.stage === "compare" ? "同集多版本比较中" : "等待下载槽位"))}{item.wait_until ? ` · 约 ${new Date(String(item.wait_until)).toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit"})} 开始` : ""}</span></div>}
      {status === "pending_upload" && <div className="task-bar-meta"><span>{size(item.total_size || item.size)}</span><span>{item.stage==="cd2_copy" ? "上传对账中" : "等待上传槽位"}</span></div>}
      {failed && <>
        <div className="task-fail-reason"><CircleAlert/><div>{item.error || "任务失败"}</div></div>
        <div className="task-fail-actions">
          <button type="button" className="task-fail-retry" disabled={busy} onClick={()=>void onAction("retry",[String(item.task_id || item.gopeed_task_id || item.id)])}>重试</button>
          <button type="button" className="task-fail-del" disabled={busy} onClick={del}>删除</button>
        </div>
      </>}
    </div>
  </article>;
});
function statusText(value:string){return ({downloading:"下载中",uploading:"上传中",pending_download:"排队下载",pending_upload:"排队上传",waiting:"待确认",done:"已完成",failed:"失败"} as Record<string,string>)[value]||value;}
function CalendarView({items,start,error,open}:{items:Row[];start:string;error:string;open:(x:Row)=>void}) { const [selected,setSelected]=useState(start); useEffect(()=>setSelected(start),[start]); const days=Array.from({length:30},(_,i)=>{const date=new Date(`${start||new Date().toISOString().slice(0,10)}T12:00:00`);date.setDate(date.getDate()+i);return date.toISOString().slice(0,10);}); const grouped=items.filter(x=>!selected||x.air_date===selected); return <div className="calendar-view">{error&&<InlineMessage text={error} retry={()=>window.dispatchEvent(new CustomEvent("horizon-calendar-retry"))}/>}<div className="date-strip">{days.map((date,i)=><button key={date} aria-pressed={selected===date} className={selected===date?"selected":""} onClick={()=>setSelected(date)}><span>{i===0?"今天":new Date(`${date}T12:00:00`).toLocaleDateString("zh-CN",{weekday:"short"})}</span><b>{Number(date.slice(-2))}</b></button>)}</div>{grouped.length?<div className="airing-list">{grouped.map((item,i)=><button className="airing-card" key={`${item.tmdb_id}-${i}`} onClick={()=>open(item)}><div className="airing-poster">{item.poster_url&&<img onError={e=>{(e.currentTarget as HTMLImageElement).style.display="none";}} src={item.poster_url} alt=""/>}</div><div><b>{item.title}</b><span>{item.episode_name||`第 ${item.season_number||""} 季 第 ${item.episode_number||""} 集`}</span><small>{item.air_date}</small></div><ChevronRight/></button>)}</div>:<EmptyState title="当天暂无播出" detail="仅显示 TMDB 提供的未来播出日期。"/>}</div>; }

export default App;
