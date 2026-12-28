from __future__ import annotations

import logging
import sqlite3
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def normalize_search_name(value: Any) -> str:
    import unicodedata
    import re
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(value or "")).casefold(), flags=re.UNICODE)


class ChannelDatabase:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=10000")
        return connection

    def initialize(self) -> None:
        with self._lock, self.connect() as db:
            db.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS channel_messages (
                    channel_id TEXT NOT NULL,
                    message_id INTEGER NOT NULL,
                    date TEXT,
                    text TEXT NOT NULL DEFAULT '',
                    link TEXT NOT NULL DEFAULT '',
                    link_type TEXT NOT NULL DEFAULT 'unknown',
                    extract_code TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    matched_title TEXT,
                    tmdb_id INTEGER,
                    media_type TEXT,
                    poster_url TEXT,
                    rating REAL,
                    link_status TEXT NOT NULL DEFAULT 'unknown',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    matched_year TEXT NOT NULL DEFAULT '',
                    match_status TEXT NOT NULL DEFAULT '',
                    match_reason TEXT NOT NULL DEFAULT '',
                    match_candidates TEXT NOT NULL DEFAULT '[]',
                    manual_transfer_requested INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (channel_id, message_id)
                );
                CREATE INDEX IF NOT EXISTS idx_channel_messages_date
                    ON channel_messages(channel_id, date DESC, message_id DESC);
                CREATE INDEX IF NOT EXISTS idx_channel_messages_tmdb
                    ON channel_messages(channel_id, tmdb_id);
                CREATE TABLE IF NOT EXISTS title_tmdb_mapping (
                    normalized_title TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    tmdb_id INTEGER NOT NULL,
                    media_type TEXT NOT NULL,
                    year TEXT NOT NULL DEFAULT '',
                    poster_url TEXT NOT NULL DEFAULT '',
                    rating REAL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tmdb_name_cache (
                    media_type TEXT NOT NULL,
                    tmdb_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    year TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (media_type, tmdb_id)
                );
                CREATE TABLE IF NOT EXISTS task_observations (
                    task_key TEXT PRIMARY KEY,
                    first_seen_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS channel_identification_cache (
                    cache_key TEXT PRIMARY KEY, result_json TEXT NOT NULL, expires_at REAL NOT NULL,
                    rules_version TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS channel_identification_job (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1), job_json TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS identification_scan (
                    seq INTEGER PRIMARY KEY, channel_id TEXT, message_id INTEGER, priority INTEGER
                );
                CREATE INDEX IF NOT EXISTS scan_order ON identification_scan(priority,seq);
                CREATE TABLE IF NOT EXISTS ai_schedule(singleton INTEGER PRIMARY KEY, state TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS ai_refs (
                    channel_id TEXT, message_id INTEGER, name TEXT NOT NULL, title TEXT NOT NULL,
                    year TEXT, episode INTEGER, original TEXT, priority INTEGER, created REAL, job_id TEXT,
                    slot INTEGER, attempts INTEGER DEFAULT 0, outcome TEXT DEFAULT '', blocked INTEGER DEFAULT 0,
                    PRIMARY KEY(channel_id,message_id)
                );
                CREATE INDEX IF NOT EXISTS ai_refs_pending ON ai_refs(outcome,name);
                CREATE INDEX IF NOT EXISTS ai_refs_job ON ai_refs(job_id,outcome);
                CREATE TRIGGER IF NOT EXISTS ai_refs_cleanup AFTER DELETE ON channel_messages
                BEGIN DELETE FROM ai_refs WHERE channel_id=OLD.channel_id AND message_id=OLD.message_id; END;
                CREATE TRIGGER IF NOT EXISTS ai_refs_resolved AFTER UPDATE OF tmdb_id,link_status ON channel_messages
                WHEN NEW.tmdb_id IS NOT NULL OR NEW.link_status='invalid'
                BEGIN UPDATE ai_refs SET outcome=CASE WHEN NEW.tmdb_id IS NULL THEN 'filtered' ELSE 'matched' END,
                    original=NULL,blocked=0 WHERE channel_id=NEW.channel_id AND message_id=NEW.message_id AND outcome=''; END;
                CREATE TABLE IF NOT EXISTS ai_identification_daily_usage (
                    usage_date TEXT PRIMARY KEY, requests INTEGER NOT NULL DEFAULT 0,
                    identified_titles INTEGER NOT NULL DEFAULT 0, cache_hits INTEGER NOT NULL DEFAULT 0,
                    paused_reason TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS channel_transfer_requests (
                    request_id TEXT PRIMARY KEY,
                    channel_id TEXT NOT NULL,
                    message_id INTEGER NOT NULL,
                    url TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'processing',
                    message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ttd_plugin_runs (
                    request_key TEXT PRIMARY KEY,
                    plugin_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending_reconciliation',
                    job_id TEXT NOT NULL DEFAULT '',
                    result_json TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ttd_plugin_runs_status ON ttd_plugin_runs(plugin_id,status,created_at DESC);
                CREATE TABLE IF NOT EXISTS media_transfer_tasks (
                    task_id TEXT PRIMARY KEY,
                    dedupe_key TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'telegram',
                    source_url TEXT NOT NULL,
                    channel_id TEXT NOT NULL DEFAULT '',
                    message_id INTEGER,
                    tmdb_id INTEGER,
                    media_type TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    year TEXT NOT NULL DEFAULT '',
                    season INTEGER NOT NULL DEFAULT 0,
                    episode INTEGER NOT NULL DEFAULT 0,
                    gopeed_task_id TEXT NOT NULL DEFAULT '',
                    gopeed_req TEXT NOT NULL DEFAULT '',
                    download_path TEXT NOT NULL DEFAULT '',
                    planned_name TEXT NOT NULL DEFAULT '',
                    size INTEGER NOT NULL DEFAULT 0,
                    downloaded INTEGER NOT NULL DEFAULT 0,
                    speed REAL NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'downloading',
                    stage TEXT NOT NULL DEFAULT 'download',
                    error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_media_transfer_created ON media_transfer_tasks(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_media_transfer_dedupe ON media_transfer_tasks(dedupe_key,status);
                CREATE INDEX IF NOT EXISTS idx_media_transfer_episode ON media_transfer_tasks(tmdb_id,status,updated_at);
                CREATE INDEX IF NOT EXISTS idx_media_transfer_scheduler ON media_transfer_tasks(stage,status,created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_media_transfer_channel_msg ON media_transfer_tasks(channel_id,message_id,status);
                CREATE INDEX IF NOT EXISTS idx_channel_transfer_created ON channel_transfer_requests(created_at DESC);
                CREATE TABLE IF NOT EXISTS channel_sync_state (
                    channel_id TEXT PRIMARY KEY,
                    oldest_message_id INTEGER NOT NULL DEFAULT 0,
                    newest_message_id INTEGER NOT NULL DEFAULT 0,
                    stored_count INTEGER NOT NULL DEFAULT 0,
                    backfill_complete INTEGER NOT NULL DEFAULT 0,
                    last_sync_at TEXT,
                    last_error TEXT NOT NULL DEFAULT ''
                );
                """
            )
            # In-place migration for databases created before channel names were persisted.
            columns = {row[1] for row in db.execute("PRAGMA table_info(channel_sync_state)").fetchall()}
            if "title" not in columns:
                db.execute("ALTER TABLE channel_sync_state ADD COLUMN title TEXT NOT NULL DEFAULT ''")
            if "username" not in columns:
                db.execute("ALTER TABLE channel_sync_state ADD COLUMN username TEXT NOT NULL DEFAULT ''")
            message_columns = {row[1] for row in db.execute("PRAGMA table_info(channel_messages)").fetchall()}
            if "matched_year" not in message_columns:
                db.execute("ALTER TABLE channel_messages ADD COLUMN matched_year TEXT NOT NULL DEFAULT ''")
            if "match_status" not in message_columns:
                db.execute("ALTER TABLE channel_messages ADD COLUMN match_status TEXT NOT NULL DEFAULT ''")
            if "match_reason" not in message_columns:
                db.execute("ALTER TABLE channel_messages ADD COLUMN match_reason TEXT NOT NULL DEFAULT ''")
            if "match_candidates" not in message_columns:
                db.execute("ALTER TABLE channel_messages ADD COLUMN match_candidates TEXT NOT NULL DEFAULT '[]'")
            media_columns = {row[1] for row in db.execute("PRAGMA table_info(media_transfer_tasks)").fetchall()}
            if "gopeed_req" not in media_columns:
                db.execute("ALTER TABLE media_transfer_tasks ADD COLUMN gopeed_req TEXT NOT NULL DEFAULT ''")
            plugin_run_columns = {row[1] for row in db.execute("PRAGMA table_info(ttd_plugin_runs)").fetchall()}
            if "job_id" not in plugin_run_columns:
                db.execute("ALTER TABLE ttd_plugin_runs ADD COLUMN job_id TEXT NOT NULL DEFAULT ''")
            if "result_json" not in plugin_run_columns:
                db.execute("ALTER TABLE ttd_plugin_runs ADD COLUMN result_json TEXT NOT NULL DEFAULT ''")
            if "payload_json" not in plugin_run_columns:
                db.execute("ALTER TABLE ttd_plugin_runs ADD COLUMN payload_json TEXT NOT NULL DEFAULT ''")
            if "upload_backup_path" not in media_columns:
                db.execute("ALTER TABLE media_transfer_tasks ADD COLUMN upload_backup_path TEXT NOT NULL DEFAULT ''")
            if "media_metadata" not in media_columns:
                db.execute("ALTER TABLE media_transfer_tasks ADD COLUMN media_metadata TEXT NOT NULL DEFAULT ''")
            if "manual_transfer_requested" not in message_columns:
                db.execute("ALTER TABLE channel_messages ADD COLUMN manual_transfer_requested INTEGER NOT NULL DEFAULT 0")
            if "auto_processed_at" not in message_columns:
                db.execute("ALTER TABLE channel_messages ADD COLUMN auto_processed_at TEXT NOT NULL DEFAULT ''")
            db.execute(
                "INSERT OR IGNORE INTO title_tmdb_mapping(normalized_title,title,tmdb_id,media_type,year,updated_at) VALUES(?,?,?,?,?,?)",
                (normalize_search_name("凡人修仙传"), "凡人修仙传", 106449, "tv", "", self.now()),
            )
            self._fts_available = True
            try:
                db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS channel_message_fts USING fts5(title,matched_title,text,channel_id UNINDEXED,message_id UNINDEXED,tokenize='trigram')")
                missing = db.execute("SELECT m.rowid,m.title,m.matched_title,m.text,m.channel_id,m.message_id FROM channel_messages m WHERE m.tmdb_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM channel_message_fts f WHERE f.rowid=m.rowid)").fetchall()
                db.executemany("INSERT INTO channel_message_fts(rowid,title,matched_title,text,channel_id,message_id) VALUES(?,?,?,?,?,?)", [tuple(row) for row in missing])
            except sqlite3.OperationalError:
                self._fts_available = False

    @staticmethod
    def now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def upsert_message(self, channel_id: str, item: dict[str, Any]) -> bool:
        message_id = int(item.get("id") or 0)
        if not message_id:
            return False
        now = self.now()
        values = (
            str(channel_id), message_id, item.get("date"), str(item.get("text") or ""),
            str(item.get("link") or ""), str(item.get("link_type") or "unknown"),
            str(item.get("extract_code") or ""), str(item.get("title") or ""),
            item.get("matched_title"), item.get("tmdb_id"), item.get("media_type"),
            item.get("poster_url"), item.get("rating"), str(item.get("link_status") or "unknown"),
            now, now, str(item.get("matched_year") or ""), str(item.get("match_status") or ""), str(item.get("match_reason") or ""), json.dumps(item.get("match_candidates") or [], ensure_ascii=False), int(bool(item.get("manual_transfer_requested"))),
        )
        with self._lock, self.connect() as db:
            existing = db.execute(
                "SELECT matched_title, tmdb_id, media_type, poster_url, rating, link_status, created_at, matched_year, match_status, match_reason, match_candidates, manual_transfer_requested "
                "FROM channel_messages WHERE channel_id=? AND message_id=?",
                (str(channel_id), message_id),
            ).fetchone()
            if existing:
                if item.get('_ai_ticket') and existing['tmdb_id']:
                    return False
                if values[17] == "needs_confirmation":
                    # An explicit ambiguous rematch must clear a stale TMDB identity.
                    values = (*values[:8], values[8], None, values[10], values[11], values[12],
                              existing["link_status"] if existing["link_status"] != "unknown" else values[13],
                              existing["created_at"] or values[14], now, values[16], values[17], values[18], values[19], values[20] or existing["manual_transfer_requested"])
                else:
                    values = (*values[:8], values[8] or existing["matched_title"],
                              values[9] or existing["tmdb_id"], values[10] or existing["media_type"],
                              values[11] or existing["poster_url"], values[12] if values[12] is not None else existing["rating"],
                              existing["link_status"] if existing["link_status"] != "unknown" else values[13], existing["created_at"] or values[14], now, values[16] or existing["matched_year"], values[17] or existing["match_status"], values[18] or existing["match_reason"], values[19] if values[19] != "[]" else existing["match_candidates"], values[20] or existing["manual_transfer_requested"])
            db.execute(
                """INSERT INTO channel_messages
                (channel_id,message_id,date,text,link,link_type,extract_code,title,matched_title,tmdb_id,media_type,poster_url,rating,link_status,created_at,updated_at,matched_year,match_status,match_reason,match_candidates,manual_transfer_requested)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(channel_id,message_id) DO UPDATE SET
                  date=excluded.date,text=excluded.text,link=excluded.link,link_type=excluded.link_type,
                  extract_code=excluded.extract_code,title=excluded.title,matched_title=excluded.matched_title,
                  tmdb_id=excluded.tmdb_id,media_type=excluded.media_type,poster_url=excluded.poster_url,
                  rating=excluded.rating,link_status=excluded.link_status,updated_at=excluded.updated_at,matched_year=excluded.matched_year,match_status=excluded.match_status,match_reason=excluded.match_reason,match_candidates=excluded.match_candidates,manual_transfer_requested=excluded.manual_transfer_requested""",
                values,
            )
            db.execute(
                "INSERT INTO channel_sync_state(channel_id,newest_message_id,oldest_message_id,stored_count) VALUES(?,?,?,1) "
                "ON CONFLICT(channel_id) DO UPDATE SET newest_message_id=MAX(newest_message_id,excluded.newest_message_id),stored_count=(SELECT COUNT(*) FROM channel_messages WHERE channel_id=?)",
                (str(channel_id), message_id, message_id, str(channel_id)),
            )
            if self._fts_available:
                row = db.execute("SELECT rowid,title,matched_title,text FROM channel_messages WHERE channel_id=? AND message_id=?", (str(channel_id), message_id)).fetchone()
                db.execute("DELETE FROM channel_message_fts WHERE rowid=?", (row["rowid"],))
                db.execute("INSERT INTO channel_message_fts(rowid,title,matched_title,text,channel_id,message_id) VALUES(?,?,?,?,?,?)", (row["rowid"], row["title"], row["matched_title"] or "", row["text"], str(channel_id), message_id))
            if ticket := item.get('_ai_ticket'):
                db.execute("DELETE FROM ai_refs WHERE channel_id=? AND message_id=? AND outcome!='' AND blocked=0",
                           (channel_id, message_id))
                self._enqueue(db, [{'channel_id': channel_id, 'message_id': message_id,
                                    'episode': item.get('_episode')}], ticket, '')
        return not bool(existing)

    def get_message(self, channel_id: str, message_id: int) -> dict[str, Any] | None:
        with self._lock, self.connect() as db:
            row = db.execute("SELECT * FROM channel_messages WHERE channel_id=? AND message_id=?", (str(channel_id), int(message_id))).fetchone()
        return dict(row) if row else None

    def list_messages(self, channel_id: str, page: int = 1, page_size: int = 20, query: str = "") -> tuple[list[dict[str, Any]], int]:
        page = max(1, page)
        page_size = max(1, min(page_size, 100))
        where = "WHERE channel_id=? AND link_status != 'invalid' AND tmdb_id IS NOT NULL AND matched_title IS NOT NULL AND trim(matched_title) != ''"
        args: list[Any] = [str(channel_id)]
        if query.strip():
            where += " AND (title LIKE ? OR matched_title LIKE ? OR text LIKE ?)"
            needle = f"%{query.strip()}%"
            args.extend([needle, needle, needle])
        with self._lock, self.connect() as db:
            total = int(db.execute(f"SELECT COUNT(*) FROM channel_messages {where}", args).fetchone()[0])
            rows = db.execute(
                f"SELECT * FROM channel_messages {where} ORDER BY COALESCE(date,'') DESC, message_id DESC LIMIT ? OFFSET ?",
                [*args, page_size, (page - 1) * page_size],
            ).fetchall()
        return [{**dict(row), "id": row["message_id"]} for row in rows], total

    @staticmethod
    def _dedupe_key(row: dict[str, Any]) -> str:
        """同一集多频道只留一条:已匹配按 TMDB+季集,未匹配按链接/标题。"""
        title = str(row.get("title") or "")
        tmdb_id = row.get("tmdb_id")
        if tmdb_id:
            season = 0
            episode = 0
            match = re.search(r"(?i)s(\d{1,2})\s*e(?:p)?(\d{1,4})", title)
            if match:
                season, episode = int(match.group(1)), int(match.group(2))
            else:
                season_match = re.search(r"第\s*(\d{1,2})\s*季", title)
                if season_match:
                    season = int(season_match.group(1))
                for pattern in (r"(?:更新至|更至|更到|更)\s*(\d{1,4})\s*(?:集|话|話)?",
                                r"第\s*(\d{1,4})\s*(?:集|话|話)",
                                r"(?i)(?:ep|e)\s*(\d{1,4})(?!\d)"):
                    ep_match = re.search(pattern, title)
                    if ep_match:
                        episode = int(ep_match.group(1))
                        break
            if episode:
                return f"tmdb:{tmdb_id}:s{season}e{episode}"
            return f"tmdb:{tmdb_id}:{normalize_search_name(title)}"
        link = str(row.get("link") or "").strip()
        return f"link:{link}" if link else f"title:{normalize_search_name(title)}"

    def list_channel_page(
        self,
        channel_ids: list[str],
        tab: str = "matched",
        page: int = 1,
        page_size: int = 20,
        query: str = "",
        subscribed_ids: set[int] | None = None,
        ignored_keys: set[str] | None = None,
        today_start: str = "",
        status: str = "",
    ) -> dict[str, Any]:
        """频道页:页签过滤 + 每条消息一行按发布时间倒序 + 总览计数。

        页签:matched 已匹配 / transferable 可手动转存(已匹配未订阅未处理)
        / processed 已处理(已有任务或已忽略) / unmatched 未匹配。
        """
        subscribed_ids = subscribed_ids or set()
        ignored_keys = ignored_keys or set()
        page = max(1, page)
        page_size = max(1, min(page_size, 100))
        if tab not in {"matched", "transferable", "processed", "unmatched"}:
            tab = "matched"
        if not channel_ids:
            return {"items": [], "total": 0, "counts": {}, "today": {}}
        placeholders = ",".join("?" for _ in channel_ids)
        base = f"m.channel_id IN ({placeholders}) AND m.link_status != 'invalid'"
        args: list[Any] = [str(c) for c in channel_ids]
        if query.strip():
            base += " AND (m.title LIKE ? OR m.matched_title LIKE ? OR m.text LIKE ?)"
            needle = f"%{query.strip()}%"
            args.extend([needle, needle, needle])
        processed_sql = (
            "EXISTS (SELECT 1 FROM media_transfer_tasks t "
            "WHERE t.channel_id=m.channel_id AND t.message_id=m.message_id)"
        )
        matched_sql = "m.tmdb_id IS NOT NULL AND m.matched_title IS NOT NULL AND trim(m.matched_title) != ''"
        sub_args: list[Any] = []
        if subscribed_ids:
            sub_placeholders = ",".join("?" for _ in subscribed_ids)
            subscribed_sql = f"m.tmdb_id IN ({sub_placeholders})"
            sub_args = sorted(subscribed_ids)
        else:
            subscribed_sql = "0"
        tab_sql = {
            "matched": matched_sql,
            "transferable": f"{matched_sql} AND NOT ({subscribed_sql}) AND NOT {processed_sql}",
            "processed": processed_sql,
            "unmatched": "m.tmdb_id IS NULL",
        }
        # 未匹配页签内的状态筛选:待确认 / 失败 / 其余未识别(含已过滤)。
        unmatched_status_sql = {
            "needs_confirmation": "m.tmdb_id IS NULL AND m.match_status='needs_confirmation'",
            "failed": "m.tmdb_id IS NULL AND m.match_status='failed'",
            "other": "m.tmdb_id IS NULL AND COALESCE(m.match_status,'') NOT IN ('needs_confirmation','failed')",
        }
        if status not in unmatched_status_sql:
            status = ""
        with self._lock, self.connect() as db:
            # 一次扫描算全部页签计数与今日数:原来 11 条 COUNT 各扫一遍全表,
            # processed/transferable 还带无索引 EXISTS,切页签要等数秒。
            transferable_sql = f"{matched_sql} AND NOT ({subscribed_sql}) AND NOT {processed_sql}"
            agg_args: list[Any] = [*sub_args]
            today_cases = ""
            if today_start:
                today_cases = (
                    f", SUM(CASE WHEN COALESCE(m.date,'') >= ? AND ({matched_sql}) THEN 1 ELSE 0 END)"
                    f", SUM(CASE WHEN COALESCE(m.date,'') >= ? AND ({transferable_sql}) THEN 1 ELSE 0 END)"
                    f", SUM(CASE WHEN COALESCE(m.date,'') >= ? AND m.tmdb_id IS NULL THEN 1 ELSE 0 END)"
                )
                agg_args.extend([today_start, today_start, *sub_args, today_start])
            row = db.execute(
                "SELECT "
                f"SUM(CASE WHEN {matched_sql} THEN 1 ELSE 0 END), "
                f"SUM(CASE WHEN {transferable_sql} THEN 1 ELSE 0 END), "
                f"SUM(CASE WHEN {processed_sql} THEN 1 ELSE 0 END), "
                "SUM(CASE WHEN m.tmdb_id IS NULL THEN 1 ELSE 0 END), "
                "SUM(CASE WHEN m.tmdb_id IS NULL AND m.match_status='needs_confirmation' THEN 1 ELSE 0 END), "
                "SUM(CASE WHEN m.tmdb_id IS NULL AND m.match_status='failed' THEN 1 ELSE 0 END), "
                "SUM(CASE WHEN m.tmdb_id IS NULL AND COALESCE(m.match_status,'') NOT IN ('needs_confirmation','failed') THEN 1 ELSE 0 END)"
                f"{today_cases} "
                f"FROM channel_messages m WHERE {base}",
                [*agg_args, *args],
            ).fetchone()
            values = [int(v or 0) for v in row]
            counts = {
                "matched": values[0], "transferable": values[1], "processed": values[2],
                "unmatched": values[3], "unmatched_needs_confirmation": values[4],
                "unmatched_failed": values[5], "unmatched_other": values[6],
            }
            today: dict[str, int] = {}
            if today_start:
                today = {"matched": values[7], "transferable": values[8], "unmatched": values[9]}
                today["auto_queued"] = int(db.execute(
                    f"SELECT COUNT(DISTINCT m.channel_id || ':' || m.message_id) FROM channel_messages m "
                    f"JOIN media_transfer_tasks t ON t.channel_id=m.channel_id AND t.message_id=m.message_id "
                    f"WHERE {base} AND COALESCE(m.date,'') >= ? AND t.source='auto'",
                    [*args, today_start],
                ).fetchone()[0])
            extra = sub_args if tab == "transferable" else []
            # 同剧不合并:每条频道消息一行,严格按消息发布时间倒序分页。
            # 处理状态按该消息关联任务聚合:有进行中 > 已完成 > 失败。
            task_state_sql = (
                "CASE WHEN EXISTS (SELECT 1 FROM media_transfer_tasks t WHERE t.channel_id=m.channel_id "
                "AND t.message_id=m.message_id AND t.status NOT IN ('done','failed')) THEN 'queued' "
                "WHEN EXISTS (SELECT 1 FROM media_transfer_tasks t WHERE t.channel_id=m.channel_id "
                "AND t.message_id=m.message_id AND t.status='done') THEN 'done' "
                "WHEN EXISTS (SELECT 1 FROM media_transfer_tasks t WHERE t.channel_id=m.channel_id "
                "AND t.message_id=m.message_id AND t.status='failed') THEN 'failed' ELSE '' END"
            )
            condition = unmatched_status_sql[status] if tab == "unmatched" and status else tab_sql[tab]
            rows = db.execute(
                f"SELECT m.*, s.title AS channel_title, {processed_sql} AS processed, "
                f"{task_state_sql} AS task_state, EXISTS(SELECT 1 FROM ai_refs a WHERE a.channel_id=m.channel_id "
                "AND a.message_id=m.message_id AND a.outcome='') AS ai_waiting "
                f"FROM channel_messages m LEFT JOIN channel_sync_state s ON s.channel_id=m.channel_id "
                f"WHERE {base} AND ({condition}) "
                f"ORDER BY COALESCE(m.date,'') DESC, m.message_id DESC LIMIT ? OFFSET ?",
                [*args, *extra, page_size * 3, (page - 1) * page_size],
            ).fetchall()
        items: list[dict[str, Any]] = []
        for raw in rows:
            item = dict(raw)
            key = f"{item['channel_id']}:{item['message_id']}"
            if key in ignored_keys and tab != "processed":
                continue
            item["id"] = item["message_id"]
            item["ignored"] = key in ignored_keys
            item["processed"] = bool(item.get("processed")) or item["ignored"]
            item["subscribed"] = int(item.get("tmdb_id") or 0) in subscribed_ids
            item["sources"] = [{"channel_id": item["channel_id"], "channel_title": item.get("channel_title") or item["channel_id"], "message_id": item["message_id"]}]
            try:
                item["match_candidates"] = json.loads(item.get("match_candidates") or "[]")
            except (TypeError, json.JSONDecodeError):
                item["match_candidates"] = []
            items.append(item)
            if len(items) >= page_size:
                break
        total = counts.get(f"unmatched_{status}", len(items)) if tab == "unmatched" and status else counts.get(tab, len(items))
        return {"items": items, "total": total, "counts": counts, "today": today}

    def get_identification_cache(self, cache_key: str, now: float, rules_version: str) -> dict[str, Any] | None:
        with self._lock, self.connect() as db:
            row = db.execute("SELECT result_json FROM channel_identification_cache WHERE cache_key=? AND expires_at>? AND rules_version=?", (cache_key, now, rules_version)).fetchone()
        if not row:
            return None
        try:
            return json.loads(row[0])
        except (TypeError, json.JSONDecodeError):
            return None

    def save_identification_cache(self, cache_key: str, result: dict[str, Any] | None, expires_at: float, rules_version: str) -> None:
        with self._lock, self.connect() as db:
            db.execute("INSERT INTO channel_identification_cache(cache_key,result_json,expires_at,rules_version,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(cache_key) DO UPDATE SET result_json=excluded.result_json,expires_at=excluded.expires_at,rules_version=excluded.rules_version,updated_at=excluded.updated_at", (cache_key, json.dumps(result, ensure_ascii=False) if result is not None else "null", float(expires_at), rules_version, self.now()))

    def ai_schedule(self) -> dict:
        with self._lock, self.connect() as db:
            row = db.execute('SELECT state FROM ai_schedule WHERE singleton=1').fetchone()
            return json.loads(row[0]) if row else {}

    def save_ai_schedule(self, state: dict) -> None:
        with self._lock, self.connect() as db:
            db.execute('INSERT OR REPLACE INTO ai_schedule VALUES(1,?)', (json.dumps(state),))

    def stage_scan(self, ranks: list, reset: bool = False) -> None:
        # Disk-backed priority sort. Keep only one keyset page in Python.
        with self._lock, self.connect() as db:
            if reset:
                db.execute('DELETE FROM identification_scan')
            db.executemany('INSERT INTO identification_scan(channel_id,message_id,priority) VALUES(?,?,?)', ranks)

    def scan_page(self, limit: int, after: tuple) -> list[dict]:
        with self._lock, self.connect() as db:
            return [dict(row) for row in db.execute('''SELECT m.channel_id,m.message_id,m.title,m.text,
                    m.match_status,s.priority,s.seq FROM identification_scan s JOIN channel_messages m
                    USING(channel_id,message_id) WHERE (s.priority,s.seq)>(?,?) ORDER BY s.priority,s.seq LIMIT ?''',
                    (*after, limit))]

    @staticmethod
    def _enqueue(db, refs, ticket, job_id):
        name, title, year, original, priority, created = ticket
        for ref in refs:
            keys = (str(ref['channel_id']), int(ref['message_id']))
            db.execute('''INSERT INTO ai_refs(channel_id,message_id,name,title,year,episode,original,priority,created,job_id)
                VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(channel_id,message_id) DO UPDATE SET
                name=excluded.name,title=excluded.title,year=excluded.year,episode=excluded.episode,
                original=excluded.original,priority=MIN(priority,excluded.priority),
                created=MIN(created,excluded.created),job_id=COALESCE(NULLIF(excluded.job_id,''),job_id),
                attempts=CASE WHEN name!=excluded.name OR title!=excluded.title OR year!=excluded.year
                    OR episode IS NOT excluded.episode OR original!=excluded.original THEN 0 ELSE attempts END,
                slot=CASE WHEN name!=excluded.name OR title!=excluded.title OR year!=excluded.year
                    OR episode IS NOT excluded.episode OR original!=excluded.original THEN NULL ELSE slot END,
                blocked=0 WHERE outcome='' ''', (*keys, name, title, year, ref.get('episode'), json.dumps(original, ensure_ascii=False),
                                       priority, created, job_id))
            candidates = original.get('match_candidates') or []
            db.execute("""UPDATE channel_messages SET match_status=CASE WHEN match_status='needs_confirmation'
                OR ? THEN 'needs_confirmation' ELSE 'unmatched' END,
                match_candidates=CASE WHEN match_candidates='[]' THEN ? ELSE match_candidates END,
                match_reason=CASE WHEN match_status='needs_confirmation' THEN match_reason ELSE ? END
                WHERE channel_id=? AND message_id=? AND tmdb_id IS NULL""",
                (bool(candidates), json.dumps(candidates, ensure_ascii=False),
                 original.get('match_reason', '') if candidates else 'AI 等待重试', *keys))

    def enqueue_ai(self, entries: list, job: dict) -> None:
        with self._lock, self.connect() as db:
            for refs, ticket in entries:
                for ref in refs:
                    db.execute("DELETE FROM ai_refs WHERE channel_id=? AND message_id=? AND outcome!=''",
                               (ref['channel_id'], ref['message_id']))
                self._enqueue(db, refs, ticket, job['job_id'])
            self._write_identification_job(db, job)

    def ai_window(self, size: int) -> list[dict]:
        # A title occupies one slot regardless of how many messages reference it.
        with self._lock, self.connect() as db:
            return [dict(row) for row in db.execute("""SELECT name,title,MIN(priority) AS rank,
                MIN(a.rowid) AS seq,MIN(created) AS oldest,MAX(attempts) AS attempts,MAX(slot) AS slot FROM ai_refs a
                WHERE outcome='' GROUP BY name ORDER BY rank,seq LIMIT ?""", (min(size, 100),))]

    def ai_summary(self) -> dict:
        with self._lock, self.connect() as db:
            row = db.execute("SELECT COUNT(*),COUNT(DISTINCT name),MIN(created) FROM ai_refs WHERE outcome='' ").fetchone()
            return dict(waiting=row[0], pending_titles=row[1], oldest=row[2])

    def ai_members(self, name: str) -> list[dict]:
        with self._lock, self.connect() as db:
            return [dict(row) for row in db.execute('''SELECT a.*,m.tmdb_id,m.match_status,m.link_status
                FROM ai_refs a LEFT JOIN channel_messages m USING(channel_id,message_id)
                WHERE a.name=? AND a.outcome='' LIMIT 100''', (name,))]

    def ai_ref_matches(self, channel_id, message_id, name, title, year, episode):
        with self._lock, self.connect() as db:
            row = db.execute('''SELECT name,title,year,episode,outcome,blocked FROM ai_refs
                                WHERE channel_id=? AND message_id=?''', (channel_id, message_id)).fetchone()
        return bool(row and (not row['outcome'] or row['blocked']) and
                    (row['name'], row['title'], row['year'] or '', row['episode']) ==
                    (name, title, year or '', episode))

    def ai_ref_status(self, channel_id, message_id):
        with self._lock, self.connect() as db:
            row = db.execute('SELECT outcome,blocked FROM ai_refs WHERE channel_id=? AND message_id=?',
                             (channel_id, message_id)).fetchone()
            return bool(row and (not row[0] or row[1]))

    def resume_ai(self, job_id: str, new_id: str) -> int:
        with self._lock, self.connect() as db:
            return db.execute("UPDATE ai_refs SET job_id=? WHERE job_id=? AND outcome=''",
                              (new_id, job_id)).rowcount

    def ai_cache_page(self, keys, now):
        with self._lock, self.connect() as db:
            rows = db.execute(f"SELECT cache_key,result_json,rules_version FROM channel_identification_cache "
                              f"WHERE expires_at>? AND cache_key IN ({','.join('?' for _ in keys)})", (now, *keys))
            results = {}
            for key, data, version in rows:
                try:
                    results[key] = (json.loads(data), version)
                except (ValueError, TypeError):
                    continue
            return results

    def get_identification_job(self) -> dict[str, Any] | None:
        with self._lock, self.connect() as db:
            row = db.execute("SELECT job_json FROM channel_identification_job WHERE singleton=1").fetchone()
            if not row:
                return None
            try:
                job = json.loads(row[0])
            except (TypeError, json.JSONDecodeError):
                return None
            # The base snapshot counts rule-only outcomes. AI results commit with each reference.
            if job.get('ai_count'):
                counts = dict(db.execute('SELECT outcome,COUNT(*) FROM ai_refs WHERE job_id=? GROUP BY outcome',
                                         (job['job_id'],)))
                job['ai_waiting'] = counts.pop('', 0)
                job['completed'] += job['ai_count'] - job['ai_waiting']
                for key in ('matched', 'needs_confirmation', 'failed', 'filtered'):
                    job[key] = job.get(key, 0) + counts.get(key, 0)
                if job.get('status') == 'waiting' and not job['ai_waiting']:
                    job['status'] = 'failed' if job['failed'] and not (job['matched'] or job['needs_confirmation']) else 'completed'
                    job['stage'] = 'AI' if job['failed'] else 'complete'
                if counts.get('failed') and not job.get('last_error'):
                    job['last_error'] = 'AI 识别或 TMDB 验证失败，请查看消息详情'
            # 规则段与 AI 段分开计数,合并后可能比总数多出个位数;显示层封顶,不报假进度。
            if int(job.get('total') or 0) > 0:
                job['completed'] = min(int(job.get('completed') or 0), int(job['total']))
            return job

    def save_identification_job(self, job: dict[str, Any]) -> None:
        with self._lock, self.connect() as db:
            self._write_identification_job(db, job)

    def _write_identification_job(self, db: sqlite3.Connection, job: dict[str, Any]) -> None:
        db.execute("INSERT INTO channel_identification_job(singleton,job_json,updated_at) VALUES(1,?,?) ON CONFLICT(singleton) DO UPDATE SET job_json=excluded.job_json,updated_at=excluded.updated_at", (json.dumps(job, ensure_ascii=False), self.now()))

    def ai_usage(self, day: str, budget: int) -> dict[str, Any]:
        with self._lock, self.connect() as db:
            row = db.execute("SELECT requests,identified_titles,cache_hits,paused_reason "
                             "FROM ai_identification_daily_usage WHERE usage_date=?", (day,)).fetchone()
        requests, titles, hits, reason = tuple(row) if row else (0, 0, 0, "")
        remaining = max(0, budget - requests)
        return {"date": day, "requests": requests, "identified_titles": titles, "cache_hits": hits,
                "budget": budget, "remaining": remaining, "budget_exhausted": remaining == 0,
                "paused_reason": reason or ("今日 AI 预算已用完，次日恢复" if not remaining else "")}

    def reserve_ai_request(self, day: str, budget: int, names=(), schedule=None) -> bool:
        """The conditional update and insert share a SQLite write transaction."""
        with self._lock, self.connect() as db:
            db.execute("INSERT OR IGNORE INTO ai_identification_daily_usage(usage_date,updated_at) VALUES(?,?)",
                       (day, self.now()))
            reserved = db.execute("UPDATE ai_identification_daily_usage SET requests=requests+1,updated_at=? "
                              "WHERE usage_date=? AND requests<?", (self.now(), day, budget)).rowcount == 1

            if reserved and schedule is not None:
                db.executemany("UPDATE ai_refs SET attempts=attempts+1,slot=? WHERE name=? AND outcome=''", names)
                db.execute('INSERT OR REPLACE INTO ai_schedule VALUES(1,?)', (json.dumps(schedule),))
            return reserved

    def record_ai_usage(self, day: str, titles: int = 0, hits: int = 0, pause: str | None = None) -> None:
        with self._lock, self.connect() as db:
            db.execute("INSERT INTO ai_identification_daily_usage(usage_date,identified_titles,cache_hits,paused_reason,updated_at) "
                       "VALUES(?,?,?,?,?) ON CONFLICT(usage_date) DO UPDATE SET "
                       "identified_titles=identified_titles+excluded.identified_titles,cache_hits=cache_hits+excluded.cache_hits,"
                       "paused_reason=COALESCE(?,paused_reason),updated_at=excluded.updated_at",
                       (day, titles, hits, pause or "", self.now(), pause))

    @staticmethod
    def _identification_pending_sql(retry_failed: bool, include_confirmation: bool = False) -> str:
        eligible = "tmdb_id IS NULL AND link_status!='invalid'"
        blocked = "" if retry_failed else " OR a.blocked=1"
        eligible += (" AND NOT EXISTS (SELECT 1 FROM ai_refs a WHERE a.channel_id=channel_messages.channel_id "
                     f"AND a.message_id=channel_messages.message_id AND (a.outcome=''{blocked}))")
        if retry_failed:
            return f"{eligible} AND match_status='failed'"
        extra = ", 'needs_confirmation'" if include_confirmation else ""
        return f"{eligible} AND (match_status IS NULL OR match_status IN ('', 'unmatched', 'failed'{extra}))"

    def count_unmatched_identification(self, retry_failed: bool = False, include_confirmation: bool = False) -> int:
        with self._lock, self.connect() as db:
            return int(db.execute(f"SELECT COUNT(*) FROM channel_messages WHERE {self._identification_pending_sql(retry_failed, include_confirmation)}").fetchone()[0])

    def unmatched_identification_page(
        self, limit: int = 100, after: tuple[str, str, int] | None = None, retry_failed: bool = False,
        include_confirmation: bool = False,
    ) -> list[dict[str, Any]]:
        """Fetch one keyset page. The caller never materializes the full backlog."""
        page_size = max(1, min(int(limit), 1000))
        where = self._identification_pending_sql(retry_failed, include_confirmation)
        args: list[Any] = []
        if after is not None:
            where += " AND (COALESCE(date,'')>? OR (COALESCE(date,'')=? AND channel_id>?) OR (COALESCE(date,'')=? AND channel_id=? AND message_id>?))"
            date, channel_id, message_id = after
            args.extend([date, date, channel_id, date, channel_id, int(message_id)])
        with self._lock, self.connect() as db:
            rows = db.execute(
                f"SELECT channel_id,message_id,date,title,text,link_status,match_status FROM channel_messages WHERE {where} "
                "ORDER BY COALESCE(date,''),channel_id,message_id LIMIT ?", (*args, page_size),
            ).fetchall()
        return [dict(row) for row in rows]

    def update_identification_result(
        self, refs: list[dict[str, Any]], matched: dict[str, Any] | None, reason: str = "",
        status: str = "unmatched", *, preserve: bool = False, ai_done: bool = False, blocked: bool = False, final_job: dict[str, Any] | None = None,
    ) -> int:
        if not refs:
            return 0
        now = self.now()
        with self._lock, self.connect() as db:
            count = 0
            for ref in refs:
                if ai_done:
                    db.execute("UPDATE ai_refs SET outcome=?,blocked=?,original=NULL WHERE channel_id=? AND message_id=? AND outcome=''",
                               (status, int(blocked), ref['channel_id'], ref['message_id']))
                    if preserve or ref.get('tmdb_id') or ref.get('link_status') in (None, 'invalid'):
                        continue
                if status == 'failed' and ref.get('match_status') == 'needs_confirmation':
                    continue
                if matched and matched.get("match_status") == "needs_confirmation":
                    cursor = db.execute("UPDATE channel_messages SET tmdb_id=NULL,matched_title='',matched_year='',media_type=NULL,poster_url='',rating=NULL,match_status='needs_confirmation',match_reason=?,match_candidates=?,updated_at=? WHERE channel_id=? AND message_id=? AND tmdb_id IS NULL", (str(matched.get("match_reason") or reason), json.dumps(matched.get("match_candidates") or [], ensure_ascii=False), now, str(ref['channel_id']), int(ref['message_id'])))
                elif matched and matched.get("tmdb_id") and matched.get("media_type") in {'movie','tv'}:
                    cursor = db.execute("UPDATE channel_messages SET matched_title=?,matched_year=?,tmdb_id=?,media_type=?,poster_url=?,rating=?,match_status='matched',match_reason=?,match_candidates='[]',updated_at=? WHERE channel_id=? AND message_id=? AND tmdb_id IS NULL", (str(matched.get('matched_title') or matched.get('title') or ''),str(matched.get('matched_year') or matched.get('year') or ''),int(matched['tmdb_id']),matched['media_type'],str(matched.get('poster_url') or ''),matched.get('rating'),str(matched.get('match_reason') or reason),now,str(ref['channel_id']),int(ref['message_id'])))
                else:
                    cursor = db.execute("UPDATE channel_messages SET match_status=?,match_reason=?,match_candidates='[]',updated_at=? WHERE channel_id=? AND message_id=? AND tmdb_id IS NULL", (status, reason, now, str(ref['channel_id']), int(ref['message_id'])))
                count += max(0, cursor.rowcount)
            if final_job is not None:
                # Publish the single-message result and terminal status in one transaction.
                self._write_identification_job(db, final_job)
            return count

    def get_title_tmdb_mapping(self, title: str) -> dict[str, Any] | None:
        with self._lock, self.connect() as db:
            row = db.execute("SELECT * FROM title_tmdb_mapping WHERE normalized_title=?", (normalize_search_name(title),)).fetchone()
        return dict(row) if row else None

    def save_title_tmdb_mapping(self, title: str, matched: dict[str, Any]) -> None:
        normalized = normalize_search_name(title)
        tmdb_id = int(matched.get("tmdb_id") or 0)
        media_type = str(matched.get("media_type") or "")
        if not normalized or tmdb_id <= 0 or media_type not in {"movie", "tv"}:
            return
        with self._lock, self.connect() as db:
            db.execute(
                "INSERT INTO title_tmdb_mapping(normalized_title,title,tmdb_id,media_type,year,poster_url,rating,updated_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(normalized_title) DO UPDATE SET title=excluded.title,tmdb_id=excluded.tmdb_id,media_type=excluded.media_type,year=excluded.year,poster_url=excluded.poster_url,rating=excluded.rating,updated_at=excluded.updated_at",
                (normalized, str(title).strip(), tmdb_id, media_type, str(matched.get("year") or ""), str(matched.get("poster_url") or ""), matched.get("rating"), self.now()),
            )

    def request_manual_transfer_confirmation(self, channel_id: str, message_id: int) -> bool:
        with self._lock, self.connect() as db:
            cursor = db.execute("UPDATE channel_messages SET manual_transfer_requested=1,updated_at=? WHERE channel_id=? AND message_id=? AND match_status='needs_confirmation'", (self.now(), str(channel_id), int(message_id)))
        return cursor.rowcount > 0

    def list_match_confirmations(self, limit: int = 500) -> list[dict[str, Any]]:
        with self._lock, self.connect() as db:
            rows = db.execute("SELECT * FROM channel_messages WHERE match_status='needs_confirmation' AND manual_transfer_requested=1 AND link_status!='invalid' ORDER BY COALESCE(date,'') DESC,message_id DESC LIMIT ?", (max(1,min(int(limit),2000)),)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["match_candidates"] = json.loads(item.get("match_candidates") or "[]")
            except (TypeError, json.JSONDecodeError):
                item["match_candidates"] = []
            result.append(item)
        return result

    def apply_manual_match(self, channel_id: str, message_id: int, matched: dict[str, Any]) -> bool:
        if not matched.get("tmdb_id") or matched.get("media_type") not in {"movie", "tv"}:
            return False
        with self._lock, self.connect() as db:
            cursor = db.execute(
                "UPDATE channel_messages SET matched_title=?,matched_year=?,tmdb_id=?,media_type=?,poster_url=?,rating=?,match_status='matched',match_reason='',match_candidates='[]',manual_transfer_requested=0,updated_at=? WHERE channel_id=? AND message_id=?",
                (str(matched.get("matched_title") or matched.get("title") or ""), str(matched.get("matched_year") or matched.get("year") or ""), int(matched["tmdb_id"]), matched["media_type"], str(matched.get("poster_url") or ""), matched.get("rating"), self.now(), str(channel_id), int(message_id)),
            )
        return cursor.rowcount > 0

    def create_transfer_request(self, request_id: str, channel_id: str, message_id: int, url: str, title: str) -> None:
        now=self.now()
        with self._lock,self.connect() as db:
            db.execute("INSERT INTO channel_transfer_requests(request_id,channel_id,message_id,url,title,status,message,created_at,updated_at) VALUES(?,?,?,?,?,'processing','',?,?)",(request_id,str(channel_id),int(message_id),url,title,now,now))

    def get_transfer_request(self, request_id: str) -> dict[str, Any] | None:
        with self._lock,self.connect() as db:
            row=db.execute("SELECT * FROM channel_transfer_requests WHERE request_id=?",(request_id,)).fetchone()
        return dict(row) if row else None

    def update_transfer_request(self, request_id: str, status: str, message: str = "") -> None:
        with self._lock,self.connect() as db:
            db.execute("UPDATE channel_transfer_requests SET status=?,message=?,updated_at=? WHERE request_id=?",(status,message,self.now(),request_id))

    def reserve_ttd_plugin_run(self, plugin_id: str, request_key: str, payload_json: str = "") -> dict[str, Any]:
        """Persist an idempotency key before an external plugin run is submitted."""
        now = self.now()
        with self._lock, self.connect() as db:
            rows = db.execute(
                "SELECT * FROM ttd_plugin_runs WHERE plugin_id=? AND status='pending_reconciliation' ORDER BY created_at DESC",
                (str(plugin_id),),
            ).fetchall()
            # Every unresolved intent blocks a new run, including legacy keys.
            if rows:
                return {**dict(rows[0]), "reserved_new": False}
            db.execute(
                "INSERT INTO ttd_plugin_runs(request_key,plugin_id,status,payload_json,created_at,updated_at) VALUES(?,?,'pending_reconciliation',?,?,?)",
                (str(request_key), str(plugin_id), str(payload_json), now, now),
            )
            return {**dict(db.execute("SELECT * FROM ttd_plugin_runs WHERE request_key=?", (str(request_key),)).fetchone()), "reserved_new": True}

    def mark_ttd_plugin_run_accepted(self, request_key: str, job_id: str = "", result_json: str = "") -> None:
        with self._lock, self.connect() as db:
            db.execute("UPDATE ttd_plugin_runs SET status='accepted',job_id=?,result_json=?,updated_at=? WHERE request_key=?", (str(job_id), str(result_json), self.now(), str(request_key)))

    def list_pending_ttd_plugin_runs(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock, self.connect() as db:
            rows = db.execute("SELECT * FROM ttd_plugin_runs WHERE status='pending_reconciliation' ORDER BY created_at LIMIT ?", (max(1, min(int(limit), 500)),)).fetchall()
        return [dict(row) for row in rows]

    def get_ttd_plugin_run(self, request_key: str) -> dict[str, Any] | None:
        with self._lock, self.connect() as db:
            row = db.execute("SELECT * FROM ttd_plugin_runs WHERE request_key=?", (str(request_key),)).fetchone()
        return dict(row) if row else None

    def latest_ttd_plugin_run(self, plugin_id: str) -> dict[str, Any] | None:
        with self._lock, self.connect() as db:
            row = db.execute("SELECT * FROM ttd_plugin_runs WHERE plugin_id=? AND status='pending_reconciliation' ORDER BY created_at DESC LIMIT 1", (str(plugin_id),)).fetchone()
        return dict(row) if row else None

    def channel_label(self, channel_id: Any) -> str:
        """频道名(@username) 供日志溯源；无名时退回 ID。"""
        cid = str(channel_id or "").strip()
        if not cid:
            return "无频道"
        try:
            sync = self.get_sync(cid)
        except Exception:
            return cid
        title = str(sync.get("title") or "").strip()
        username = str(sync.get("username") or "").strip()
        if title and username:
            return f"{title}(@{username})"
        return title or (f"@{username}" if username else cid)

    def create_media_task(self, task: dict[str, Any]) -> bool:
        now = self.now()
        with self._lock, self.connect() as db:
            existing = db.execute(
                "SELECT task_id FROM media_transfer_tasks WHERE dedupe_key=? AND status NOT IN ('failed','done') ORDER BY created_at DESC LIMIT 1",
                (str(task["dedupe_key"]),),
            ).fetchone()
            if existing:
                return False
            db.execute(
                """INSERT INTO media_transfer_tasks
                (task_id,dedupe_key,source,source_url,channel_id,message_id,tmdb_id,media_type,title,year,season,episode,gopeed_task_id,gopeed_req,download_path,planned_name,size,downloaded,speed,status,stage,error,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (str(task["task_id"]),str(task["dedupe_key"]),str(task.get("source") or "telegram"),str(task["source_url"]),str(task.get("channel_id") or ""),task.get("message_id"),task.get("tmdb_id"),str(task.get("media_type") or ""),str(task.get("title") or ""),str(task.get("year") or ""),int(task.get("season") or 0),int(task.get("episode") or 0),str(task.get("gopeed_task_id") or ""),str(task.get("gopeed_req") or ""),str(task.get("download_path") or ""),str(task.get("planned_name") or ""),int(task.get("size") or 0),int(task.get("downloaded") or 0),float(task.get("speed") or 0),str(task.get("status") or "downloading"),str(task.get("stage") or "download"),str(task.get("error") or ""),now,now),
            )
            logging.info(
                "任务创建 title=%s S%02dE%02d source=%s channel=%s channel_id=%s message_id=%s tmdb_id=%s",
                task.get("title") or "", int(task.get("season") or 0), int(task.get("episode") or 0),
                task.get("source") or "", self.channel_label(task.get("channel_id")),
                task.get("channel_id") or "", task.get("message_id"), task.get("tmdb_id"),
            )
            return True

    def delete_media_task(self, task_id: str) -> bool:
        with self._lock, self.connect() as db:
            cursor = db.execute("DELETE FROM media_transfer_tasks WHERE task_id=?", (str(task_id),))
        return cursor.rowcount > 0

    def get_media_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock, self.connect() as db:
            row = db.execute("SELECT * FROM media_transfer_tasks WHERE task_id=?", (str(task_id),)).fetchone()
        return dict(row) if row else None

    def list_media_tasks(self, limit: int = 500) -> list[dict[str, Any]]:
        with self._lock, self.connect() as db:
            rows = db.execute("SELECT * FROM media_transfer_tasks ORDER BY created_at DESC LIMIT ?", (max(1,min(int(limit),2000)),)).fetchall()
        return [dict(row) for row in rows]

    def list_active_media_tasks(self) -> list[dict[str, Any]]:
        with self._lock, self.connect() as db:
            rows = db.execute("SELECT * FROM media_transfer_tasks WHERE status NOT IN ('done','failed') ORDER BY created_at DESC").fetchall()
        return [dict(row) for row in rows]

    def active_task_summary(self) -> list[dict[str, Any]]:
        """Aggregate only on demand. Age since creation differs from idle time."""
        with self._lock, self.connect() as db:
            rows = db.execute("""
                SELECT status, stage, COUNT(*) AS count,
                    MAX(MAX(0, strftime('%s','now') - strftime('%s',created_at))) AS oldest_age_seconds,
                    MAX(MAX(0, strftime('%s','now') - strftime('%s',updated_at))) AS longest_idle_seconds
                FROM media_transfer_tasks WHERE status NOT IN ('done','failed')
                GROUP BY status, stage ORDER BY status, stage
            """).fetchall()
        return [dict(row) for row in rows]

    def episode_candidates(self, tmdb_ids: set[int], source_url: str | None = None,
                           include_recent: bool = True) -> list[dict[str, Any]]:
        """Keep active episodes, same-share completions and the automatic two-hour grace period."""
        if not tmdb_ids:
            return []
        ids = ",".join("?" for _ in tmdb_ids)
        with self._lock, self.connect() as db:
            rows = db.execute(f"""
                SELECT task_id, tmdb_id, season, episode, stage, size
                FROM media_transfer_tasks
                WHERE tmdb_id IN ({ids}) AND (
                    status NOT IN ('failed','done') OR
                    (status='done' AND (source_url=? OR
                        (? AND julianday(updated_at) > julianday('now','-2 hours'))))
                )
                ORDER BY status='done' DESC, created_at ASC
            """, (*tmdb_ids, source_url, include_recent)).fetchall()
        return [dict(row) for row in rows]

    def list_download_scheduler_tasks(self) -> list[dict[str, Any]]:
        """Read candidates and occupied slots in one snapshot, newest first."""
        with self._lock, self.connect() as db:
            rows = db.execute("""
                SELECT task_id, stage, status, source, created_at, gopeed_task_id,
                       size, planned_name, gopeed_req
                FROM media_transfer_tasks
                WHERE (stage IN ('compare','download') AND status='pending_download')
                   OR (stage='download' AND status='downloading' AND gopeed_task_id!='')
                   OR (stage='submit' AND status='pending_reconciliation')
                ORDER BY created_at DESC, rowid DESC
            """).fetchall()
        return [dict(row) for row in rows]

    def list_pending_submissions(self) -> list[dict[str, Any]]:
        with self._lock, self.connect() as db:
            rows = db.execute("""
                SELECT task_id, planned_name, created_at, updated_at FROM media_transfer_tasks
                WHERE stage='submit' AND status='pending_reconciliation' AND gopeed_task_id=''
                ORDER BY created_at
            """).fetchall()
        return [dict(row) for row in rows]

    def active_media_task(self, dedupe_key: str) -> dict[str, Any] | None:
        with self._lock, self.connect() as db:
            row = db.execute("SELECT * FROM media_transfer_tasks WHERE dedupe_key=? AND status NOT IN ('failed','done') ORDER BY created_at DESC LIMIT 1", (str(dedupe_key),)).fetchone()
        return dict(row) if row else None

    def update_media_task(self, task_id: str, *, expected_updated_at: str | None = None, **fields: Any) -> bool:
        """Guard delayed poll results against newer task changes when requested."""
        allowed = {"gopeed_task_id","gopeed_req","download_path","planned_name","size","downloaded","speed","status","stage","error","media_metadata","upload_backup_path"}
        values = {key:value for key,value in fields.items() if key in allowed}
        if not values:
            return False
        values["updated_at"] = self.now()
        assignments = ",".join(f"{key}=?" for key in values)
        with self._lock, self.connect() as db:
            before = None
            if values.get("status") in {"failed", "done"}:
                row = db.execute("SELECT * FROM media_transfer_tasks WHERE task_id=?", (str(task_id),)).fetchone()
                before = dict(row) if row else None
            query = f"UPDATE media_transfer_tasks SET {assignments} WHERE task_id=?"
            params = [*values.values(), str(task_id)]
            if expected_updated_at is not None:
                query += " AND updated_at=?"
                params.append(expected_updated_at)
            if not db.execute(query, params).rowcount:
                return False
        if before and before.get("status") != values.get("status"):
            log = logging.warning if values["status"] == "failed" else logging.info
            log(
                "任务%s title=%s S%02dE%02d source=%s channel=%s channel_id=%s message_id=%s stage=%s error=%s",
                "失败" if values["status"] == "failed" else "完成",
                before.get("title") or "", int(before.get("season") or 0), int(before.get("episode") or 0),
                before.get("source") or "", self.channel_label(before.get("channel_id")),
                before.get("channel_id") or "", before.get("message_id"),
                values.get("stage") or before.get("stage") or "", values.get("error") or before.get("error") or "",
            )
        return True

    def observe_task(self, task_key: str, observed_at: str | None = None) -> str:
        value = observed_at or self.now()
        with self._lock, self.connect() as db:
            db.execute("INSERT INTO task_observations(task_key,first_seen_at) VALUES(?,?) ON CONFLICT(task_key) DO NOTHING", (task_key, value))
            row = db.execute("SELECT first_seen_at FROM task_observations WHERE task_key=?", (task_key,)).fetchone()
        return str(row[0])

    def list_tmdb_ids(self) -> list[tuple[str, int]]:
        with self._lock, self.connect() as db:
            rows = db.execute("SELECT DISTINCT COALESCE(media_type, 'movie'), tmdb_id FROM channel_messages WHERE tmdb_id IS NOT NULL").fetchall()
        return [(str(row[0]), int(row[1])) for row in rows]

    def list_tmdb_ids_needing_backfill(self) -> list[tuple[str, int]]:
        with self._lock, self.connect() as db:
            rows = db.execute(
                "SELECT DISTINCT COALESCE(media_type,'movie'), tmdb_id FROM channel_messages "
                "WHERE tmdb_id IS NOT NULL AND (matched_title IS NULL OR trim(matched_title)='' OR matched_title=title OR matched_year IS NULL OR trim(matched_year)='')"
            ).fetchall()
        return [(str(row[0]), int(row[1])) for row in rows]

    def list_tmdb_name_cache(self) -> list[dict[str, Any]]:
        with self._lock, self.connect() as db:
            rows = db.execute("SELECT media_type,tmdb_id,title,year FROM tmdb_name_cache WHERE trim(title)!=''").fetchall()
        return [dict(row) for row in rows]

    def get_tmdb_name_cache(self, media_type: str, tmdb_id: int) -> dict[str, Any] | None:
        with self._lock, self.connect() as db:
            row = db.execute("SELECT media_type, tmdb_id, title, year FROM tmdb_name_cache WHERE media_type=? AND tmdb_id=?", (media_type, int(tmdb_id))).fetchone()
        return dict(row) if row else None

    def save_tmdb_name_cache(self, media_type: str, tmdb_id: int, title: str, year: str) -> None:
        with self._lock, self.connect() as db:
            db.execute("INSERT INTO tmdb_name_cache(media_type,tmdb_id,title,year,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(media_type,tmdb_id) DO UPDATE SET title=excluded.title,year=excluded.year,updated_at=excluded.updated_at", (media_type, int(tmdb_id), title, year, self.now()))
            db.execute("UPDATE channel_messages SET matched_title=?,matched_year=?,updated_at=? WHERE media_type=? AND tmdb_id=?", (title, year, self.now(), media_type, int(tmdb_id)))
            if self._fts_available:
                rows = db.execute("SELECT rowid,title,matched_title,text,channel_id,message_id FROM channel_messages WHERE media_type=? AND tmdb_id=?", (media_type, int(tmdb_id))).fetchall()
                for row in rows:
                    db.execute("DELETE FROM channel_message_fts WHERE rowid=?", (row["rowid"],))
                    db.execute("INSERT INTO channel_message_fts(rowid,title,matched_title,text,channel_id,message_id) VALUES(?,?,?,?,?,?)", tuple(row))

    def find_tmdb_matches_by_title(self, title: str) -> list[dict[str, Any]]:
        """List TMDB IDs attached to an exact canonical channel title."""
        with self._lock, self.connect() as db:
            rows = db.execute(
                "SELECT DISTINCT tmdb_id, media_type, matched_title FROM channel_messages "
                "WHERE tmdb_id IS NOT NULL AND matched_title=? ORDER BY tmdb_id",
                (str(title or '').strip(),),
            ).fetchall()
        return [dict(row) for row in rows]

    def find_tmdb_by_title(self, title: str) -> dict[str, Any] | None:
        """Resolve a title only when channel matches identify one TMDB item."""
        matches = self.find_tmdb_matches_by_title(title)
        return matches[0] if len(matches) == 1 else None

    def media_info_by_tmdb_ids(self, tmdb_ids: list[int]) -> dict[int, dict[str, Any]]:
        """Poster/year/rating for subscribed TMDB IDs from matched channel rows."""
        ids = [int(x) for x in tmdb_ids if int(x or 0) > 0]
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        with self._lock, self.connect() as db:
            rows = db.execute(
                f"SELECT tmdb_id, matched_title, matched_year, poster_url, rating FROM channel_messages "
                f"WHERE tmdb_id IN ({marks}) AND poster_url IS NOT NULL AND poster_url != '' "
                f"ORDER BY COALESCE(date,'') DESC, message_id DESC",
                ids,
            ).fetchall()
            mapping = db.execute(
                f"SELECT tmdb_id, title, year, poster_url, rating FROM title_tmdb_mapping WHERE tmdb_id IN ({marks})",
                ids,
            ).fetchall()
        info: dict[int, dict[str, Any]] = {}
        for row in mapping:
            info[int(row["tmdb_id"])] = {"title": row["title"], "year": row["year"] or "", "poster_url": row["poster_url"] or "", "rating": row["rating"]}
        for row in rows:
            key = int(row["tmdb_id"])
            if key not in info or not info[key].get("poster_url"):
                info[key] = {"title": row["matched_title"] or "", "year": row["matched_year"] or "", "poster_url": row["poster_url"] or "", "rating": row["rating"]}
        return info

    def search_resource_groups(self, query: str, active_channels: list[str] | None, tmdb_id: int | None = None, limit: int = 100, include_unmatched: bool = False) -> list[dict[str, Any]]:
        active = [str(x) for x in active_channels] if active_channels is not None else None
        if active_channels is not None and not active: return []
        clauses = ["m.link_status != 'invalid'"]
        args: list[Any] = []
        if active is not None:
            marks = ",".join("?" for _ in active)
            clauses.insert(0, f"m.channel_id IN ({marks})")
            args.extend(active)
        if not include_unmatched:
            clauses.extend(["m.tmdb_id IS NOT NULL", "m.matched_title IS NOT NULL", "trim(m.matched_title) != ''"])
        if tmdb_id is None and query.strip().isdigit():
            tmdb_id = int(query.strip())
        if tmdb_id:
            clauses.append("m.tmdb_id=?"); args.append(int(tmdb_id))
        if query.strip() and not tmdb_id:
            cleaned = query.strip()
            if self._fts_available and len(cleaned) >= 3:
                clauses.append("m.rowid IN (SELECT rowid FROM channel_message_fts WHERE channel_message_fts MATCH ?)")
                args.append('"' + cleaned.replace('"', '""') + '"')
            else:
                clauses.append("(m.title LIKE ? OR m.matched_title LIKE ? OR m.text LIKE ?)")
                needle=f"%{cleaned}%"; args.extend([needle,needle,needle])
        sql = f"SELECT m.*,s.title AS channel_title FROM channel_messages m LEFT JOIN channel_sync_state s ON s.channel_id=m.channel_id WHERE {' AND '.join(clauses)} ORDER BY COALESCE(m.date,'') DESC,m.message_id DESC LIMIT ?"
        args.append(max(1,min(int(limit),500)))
        with self._lock, self.connect() as db:
            rows=[dict(row) for row in db.execute(sql,args).fetchall()]
        groups: dict[str,dict[str,Any]]={}
        for row in rows:
            key=str(row.get("tmdb_id") or normalize_search_name(row.get("matched_title") or row.get("title")))
            group=groups.get(key)
            if group is None:
                group={"tmdb_id":row.get("tmdb_id"),"media_type":row.get("media_type"),"title":row.get("matched_title") or row.get("title") or "未命名资源","year":row.get("matched_year") or "","poster_url":row.get("poster_url") or "","rating":row.get("rating"),"share_count":0,"latest_time":row.get("date") or row.get("created_at"),"channels":[],"items":[]}
                groups[key]=group
            group["share_count"]+=1
            if str(row.get("date") or "")>str(group.get("latest_time") or ""): group["latest_time"]=row.get("date")
            if row.get("channel_id") not in group["channels"]: group["channels"].append(row.get("channel_id"))
            group["items"].append({"id":row.get("message_id"),"message_id":row.get("message_id"),"channel_id":row.get("channel_id"),"channel_title":row.get("channel_title") or row.get("channel_id"),"title":row.get("title"),"matched_title":row.get("matched_title"),"matched_year":row.get("matched_year"),"date":row.get("date"),"link":row.get("link"),"link_type":row.get("link_type"),"extract_code":row.get("extract_code"),"tmdb_id":row.get("tmdb_id"),"media_type":row.get("media_type"),"poster_url":row.get("poster_url"),"rating":row.get("rating"),"text":row.get("text")})
        return sorted(groups.values(),key=lambda item:str(item.get("latest_time") or ""),reverse=True)

    def unmatched_title_groups(self, limit: int = 500) -> list[dict[str, Any]]:
        with self._lock, self.connect() as db:
            # Order by date, not message_id: ids are per-channel, so sorting
            # by id alone starves the channel with smaller ids forever.
            rows = db.execute("SELECT channel_id,message_id,title,text,link,link_type,extract_code,date FROM channel_messages WHERE tmdb_id IS NULL AND link_status!='invalid' ORDER BY COALESCE(date,'') DESC,message_id DESC LIMIT ?", (max(1,min(limit,5000)),)).fetchall()
        groups: dict[str,dict[str,Any]]={}
        for row in rows:
            item=dict(row)
            title=normalize_search_name(item.get("title") or "")
            if not title: continue
            group=groups.setdefault(title,{"title":item.get("title") or "","message_refs":[]})
            group["message_refs"].append((str(item["channel_id"]),int(item["message_id"])))
        return list(groups.values())

    def apply_tmdb_match(self, refs: list[tuple[str,int]], matched: dict[str,Any]) -> int:
        if not refs: return 0
        count=0
        with self._lock, self.connect() as db:
            for channel_id,message_id in refs:
                if matched.get("match_status") == "needs_confirmation":
                    cursor=db.execute("UPDATE channel_messages SET matched_title='',matched_year='',tmdb_id=NULL,media_type=NULL,poster_url='',rating=NULL,match_status='needs_confirmation',match_reason=?,match_candidates=?,updated_at=? WHERE channel_id=? AND message_id=? AND tmdb_id IS NULL", (str(matched.get("match_reason") or "同名版本待确认"), json.dumps(matched.get("match_candidates") or [], ensure_ascii=False), self.now(), channel_id, message_id))
                else:
                    if not matched.get("tmdb_id"): continue
                    cursor=db.execute("UPDATE channel_messages SET matched_title=?,matched_year=?,tmdb_id=?,media_type=?,poster_url=?,rating=?,match_status='matched',match_reason=?,match_candidates='[]',updated_at=? WHERE channel_id=? AND message_id=? AND tmdb_id IS NULL", (matched.get("title") or "", matched.get("year") or "", int(matched["tmdb_id"]), matched.get("media_type"), matched.get("poster_url") or "", matched.get("rating"), str(matched.get("match_reason") or ""), self.now(), channel_id, message_id))
                count+=cursor.rowcount
                if cursor.rowcount and self._fts_available:
                    row=db.execute("SELECT rowid,title,matched_title,text,channel_id,message_id FROM channel_messages WHERE channel_id=? AND message_id=?",(channel_id,message_id)).fetchone()
                    db.execute("DELETE FROM channel_message_fts WHERE rowid=?",(row["rowid"],))
                    db.execute("INSERT INTO channel_message_fts(rowid,title,matched_title,text,channel_id,message_id) VALUES(?,?,?,?,?,?)",tuple(row))
        return count

    def resources_for_tmdb(self, tmdb_id: int, active_channels: list[str] | None = None) -> list[dict[str, Any]]:
        return [row for group in self.search_resource_groups("", active_channels, tmdb_id=tmdb_id, limit=500) for row in group["items"]]

    def list_messages_after(self, channel_id: str, message_id: int, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock, self.connect() as db:
            rows = db.execute(
                "SELECT * FROM channel_messages WHERE channel_id=? AND message_id>? AND tmdb_id IS NOT NULL AND link_status!='invalid' ORDER BY message_id ASC LIMIT ?",
                (str(channel_id), int(message_id), max(1, min(int(limit), 500))),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_recent(self, channel_id: str | None = None, limit: int = 100, link_type: str | None = None) -> list[dict[str, Any]]:
        where = "WHERE tmdb_id IS NOT NULL AND link_status != 'invalid'"
        args: list[Any] = []
        if channel_id:
            where += " AND channel_id=?"; args.append(channel_id)
        if link_type:
            where += " AND link_type=?"; args.append(link_type)
        with self._lock, self.connect() as db:
            rows = db.execute(f"SELECT * FROM channel_messages {where} ORDER BY COALESCE(date,'') DESC, message_id DESC LIMIT ?", [*args, max(1, min(limit, 500))]).fetchall()
        return [dict(row) for row in rows]

    def list_recent_subscribed_unprocessed(self, tmdb_ids: list[int], days: int = 7, limit: int = 100) -> list[dict[str, Any]]:
        ids=[int(x) for x in tmdb_ids if int(x)>0]
        if not ids: return []
        marks=",".join("?"*len(ids))
        with self._lock, self.connect() as db:
            # 新消息优先：旧消息大多是已入库集的重复分享，跳过后不建任务，
            # 若正序取前 N 条，每轮都会卡在同一批旧消息上，新集永远排不到。
            # 已完成/已入队消息用 auto_processed_at 去重。自动任务失败后延迟重试，
            # 最多三次，避免失败任务永久把订阅消息挡在扫描队列外。
            rows=db.execute(f"""SELECT m.* FROM channel_messages m WHERE m.tmdb_id IN ({marks})
              AND m.link_status!='invalid' AND m.date >= datetime('now', ?)
              AND (COALESCE(m.auto_processed_at,'')='' OR EXISTS (SELECT 1 FROM media_transfer_tasks t WHERE t.channel_id=m.channel_id AND t.message_id=m.message_id AND t.source='auto' AND t.status='failed'))
              AND NOT EXISTS (SELECT 1 FROM media_transfer_tasks t WHERE t.channel_id=m.channel_id AND t.message_id=m.message_id
                AND t.status NOT IN ('failed','done'))
              AND (NOT EXISTS (SELECT 1 FROM media_transfer_tasks t WHERE t.channel_id=m.channel_id AND t.message_id=m.message_id)
                OR EXISTS (SELECT 1 FROM media_transfer_tasks failed
                    WHERE failed.channel_id=m.channel_id AND failed.message_id=m.message_id
                      AND failed.source='auto' AND failed.status='failed'
                      AND NOT EXISTS (SELECT 1 FROM media_transfer_tasks done
                          WHERE done.channel_id=failed.channel_id AND done.message_id=failed.message_id
                            AND done.tmdb_id=failed.tmdb_id AND done.season=failed.season AND done.episode=failed.episode
                            AND done.status='done')
                      AND (SELECT COUNT(*) FROM media_transfer_tasks attempts
                          WHERE attempts.channel_id=failed.channel_id AND attempts.message_id=failed.message_id
                            AND attempts.tmdb_id=failed.tmdb_id AND attempts.season=failed.season AND attempts.episode=failed.episode
                            AND attempts.source='auto' AND attempts.status='failed') < 3
                      AND (SELECT MAX(datetime(attempts.updated_at)) FROM media_transfer_tasks attempts
                          WHERE attempts.channel_id=failed.channel_id AND attempts.message_id=failed.message_id
                            AND attempts.tmdb_id=failed.tmdb_id AND attempts.season=failed.season AND attempts.episode=failed.episode
                            AND attempts.source='auto' AND attempts.status='failed') <= datetime('now','-10 minutes')))
              ORDER BY m.date DESC, m.message_id DESC LIMIT ?""", [*ids, f"-{max(1,int(days))} days", max(1,min(limit,500))]).fetchall()
        return [dict(r) for r in rows]

    def mark_auto_processed(self, channel_id: str, message_id: int) -> None:
        with self._lock, self.connect() as db:
            db.execute("UPDATE channel_messages SET auto_processed_at=? WHERE channel_id=? AND message_id=?",
                       (self.now(), str(channel_id), int(message_id)))

    def mark_link_invalid(self, channel_id: str, message_id: int) -> None:
        with self._lock, self.connect() as db:
            db.execute("UPDATE channel_messages SET link_status='invalid' WHERE channel_id=? AND message_id=?",
                       (str(channel_id), int(message_id)))

    def delete_message(self, channel_id: str, message_id: int) -> bool:
        with self._lock, self.connect() as db:
            if self._fts_available:
                db.execute("DELETE FROM channel_message_fts WHERE rowid IN (SELECT rowid FROM channel_messages WHERE channel_id=? AND message_id=?)", (str(channel_id), int(message_id)))
            result = db.execute("DELETE FROM channel_messages WHERE channel_id=? AND message_id=?", (str(channel_id), int(message_id)))
            db.execute("UPDATE channel_sync_state SET stored_count=(SELECT COUNT(*) FROM channel_messages WHERE channel_id=?) WHERE channel_id=?", (str(channel_id), str(channel_id)))
            return result.rowcount > 0

    def get_sync(self, channel_id: str) -> dict[str, Any]:
        with self._lock, self.connect() as db:
            row = db.execute("SELECT * FROM channel_sync_state WHERE channel_id=?", (str(channel_id),)).fetchone()
        return dict(row) if row else {"channel_id": channel_id, "oldest_message_id": 0, "newest_message_id": 0, "stored_count": 0, "backfill_complete": False, "last_sync_at": None, "last_error": "", "title": "", "username": ""}

    def update_sync(self, channel_id: str, **fields: Any) -> None:
        allowed = {"oldest_message_id", "newest_message_id", "stored_count", "backfill_complete", "last_sync_at", "last_error", "title", "username"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if not fields: return
        with self._lock, self.connect() as db:
            db.execute("INSERT INTO channel_sync_state(channel_id) VALUES(?) ON CONFLICT(channel_id) DO NOTHING", (str(channel_id),))
            db.execute(f"UPDATE channel_sync_state SET {','.join(f'{k}=?' for k in fields)} WHERE channel_id=?", [*fields.values(), str(channel_id)])

    def stats(self, channel_id: str) -> dict[str, Any]:
        return self.get_sync(channel_id)
