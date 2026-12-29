"""channel_sync（core/app 用例服务，P0.5 从 backend/main.py 下沉，行为零变化）。"""
from __future__ import annotations

import asyncio
import glob
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time
import unicodedata
import urllib.parse
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


class ChannelSyncMixin:
    def parse_tg_proxy(self, env: dict[str, str]):
        """ENV_WEB_PROXY -> Telethon proxy 元组;空=直连。"""
        raw = (env.get("ENV_WEB_PROXY") or "").strip()
        if not raw:
            return None
        parts = urllib.parse.urlsplit(raw if "://" in raw else "http://" + raw)
        if not parts.hostname:
            return None
        scheme = (parts.scheme or "http").lower()
        ptype = "socks5" if scheme.startswith("socks") else "http"
        return (ptype, parts.hostname, parts.port or 7890, True, parts.username, parts.password)

    async def fetch_tg_channels(self, channel_ids: list[str]) -> dict[str, dict[str, Any]]:
        """复用视界 TG 登录短暂连接:复制 session 到 /tmp 再连,拉频道名与
        最新 50 条消息后断开,不动原 session。
        整体失败抛错;单频道失败记 error 不影响其它频道。"""
        env = self.parse_user_env(
            await asyncio.to_thread((self.CONFIG_DIR / "horizon.env").read_text, encoding="utf-8")
        )
        api_id = (env.get("ENV_TG_API_ID") or "").strip()
        api_hash = (env.get("ENV_TG_API_HASH") or "").strip()
        if not api_id.isdigit() or not api_hash:
            raise RuntimeError("视界配置缺 ENV_TG_API_ID/ENV_TG_API_HASH")
        src = self.CONFIG_DIR / "tg_session.session"
        if not src.exists():
            raise RuntimeError("视界 TG 登录 session 不存在")
        work_dir, local = await self.copy_tg_session_to_writable(src, "channel-info")

        from telethon import TelegramClient

        client = TelegramClient(
            str(local.with_suffix("")), int(api_id), api_hash,
            proxy=self.parse_tg_proxy(env), connection_retries=2, timeout=15,
        )
        results: dict[str, dict[str, Any]] = {}
        try:
            await asyncio.wait_for(client.connect(), timeout=30)
            if not await client.is_user_authorized():
                raise RuntimeError("视界 TG 登录已失效")
            for channel in channel_ids:
                entry: dict[str, Any] = {
                    "title": "", "username": "", "messages": [],
                    "messages_total": 0, "status": "online", "error": "",
                }
                try:
                    peer: Any = int(channel) if re.fullmatch(r"-?\d+", channel) else channel
                    entity = await asyncio.wait_for(client.get_entity(peer), timeout=20)
                    entry["title"] = (
                        getattr(entity, "title", None)
                        or " ".join(
                            x for x in (
                                getattr(entity, "first_name", None),
                                getattr(entity, "last_name", None),
                            ) if x
                        )
                        or ""
                    )
                    entry["username"] = getattr(entity, "username", None) or ""
                    messages = await asyncio.wait_for(
                        client.get_messages(entity, limit=50), timeout=20
                    )
                    entry["messages"] = [self.summarize_message(m) for m in messages]
                    entry["messages_total"] = len(entry["messages"])
                except Exception as exc:  # 单频道失败降级,不影响其它频道
                    entry["status"] = "error"
                    entry["error"] = f"{type(exc).__name__}: {exc}"[:200]
                    logging.warning("频道 %s 拉取失败: %s", channel, entry["error"])
                results[channel] = entry
        finally:
            try:
                await asyncio.wait_for(client.disconnect(), timeout=10)
            except Exception:
                pass
            await asyncio.to_thread(shutil.rmtree, work_dir, ignore_errors=True)
        return results

    async def copy_tg_session_to_writable(self, src: Path, purpose: str) -> tuple[Path, Path]:
        """Copy the TG session and sidecars into the writable secrets volume."""
        await asyncio.to_thread(self.TG_SESSION_WORK_ROOT.mkdir, parents=True, exist_ok=True, mode=0o700)
        work_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix=f"{purpose}-", dir=self.TG_SESSION_WORK_ROOT))
        local = work_dir / "tg_session.session"
        for suffix in ("", "-wal", "-shm", "-journal"):
            source = Path(str(src) + suffix)
            if source.exists():
                await asyncio.to_thread(shutil.copyfile, source, str(local) + suffix)
        return work_dir, local

    async def canonical_match_for_existing(self, existing: dict[str, Any], image_base: str) -> dict[str, Any] | None:
        """Resolve an existing TMDB ID to its canonical title and year."""
        try:
            tmdb_id = int(existing.get("tmdb_id") or 0)
        except (TypeError, ValueError):
            tmdb_id = 0
        media_type = str(existing.get("media_type") or "")
        if tmdb_id <= 0 or media_type not in {"movie", "tv"}:
            return None
        cached = await asyncio.to_thread(self.CHANNEL_DB.get_tmdb_name_cache, media_type, tmdb_id)
        if cached and str(cached.get("title") or "").strip() and str(cached.get("year") or "").strip():
            return {"tmdb_id": tmdb_id, "media_type": media_type, "title": cached["title"], "year": cached["year"], "poster_url": existing.get("poster_url") or "", "rating": existing.get("rating")}
        try:
            payload, resolved_image_base = await self.tmdb_request(f"{media_type}/{tmdb_id}", {"language": "zh-CN"})
        except self.HTTPException:
            return None
        title = str((payload.get("title") if media_type == "movie" else payload.get("name")) or "").strip()
        release = payload.get("release_date") if media_type == "movie" else payload.get("first_air_date")
        year = str(release or "")[:4]
        if not title or not year:
            return None
        poster = self.tmdb_image_url(payload.get("poster_path"), resolved_image_base or image_base)
        result = {"tmdb_id": tmdb_id, "media_type": media_type, "title": title, "year": year, "poster_url": poster, "rating": payload.get("vote_average")}
        await asyncio.to_thread(self.CHANNEL_DB.save_tmdb_name_cache, media_type, tmdb_id, title, year)
        return result

    def db_item_from_match(self, item: dict[str, Any], matched: dict[str, Any] | None) -> dict[str, Any]:
        result = dict(item)
        if matched:
            result.update({
                "matched_title": matched.get("matched_title") or matched.get("title"), "tmdb_id": matched.get("tmdb_id"),
                "media_type": matched.get("media_type"), "poster_url": matched.get("poster_url"),
                "rating": matched.get("rating"), "matched_year": matched.get("matched_year") or matched.get("year") or "",
                "match_status": matched.get("match_status") or "matched", "match_reason": matched.get("match_reason") or "",
                "match_candidates": matched.get("match_candidates") or [],
            })
        return result

    async def match_synced_channel_message(self, item: dict[str, Any], existing: dict[str, Any] | None, image_base: str) -> dict[str, Any] | None:
        state = await asyncio.to_thread(self.read_phase1_state)
        settings = state.get("settings") if isinstance(state.get("settings"), dict) else {}
        if not settings.get("tmdb_auto_match_enabled", True):
            return None
        if existing and existing.get("match_status") == "filtered":
            return None
        if not (existing and existing.get("tmdb_id")):
            classification, reason = self.classify_channel_resource(str(item.get("title") or ""), str(item.get("text") or ""))
            if classification:
                return {**item, "tmdb_id":None, "match_status":classification, "match_reason":reason, "match_candidates":[]}
        subscribed = self.subscribed_entries_for_title(str(item.get("title") or ""))
        if existing and existing.get('tmdb_id') and subscribed:
            selected = await self.match_channel_rules(str(item.get("title") or ""), image_base)
            if selected:
                selected = self.apply_episode_evidence(selected, self.title_evidence(item.get('title') or '')['episode'])
            if selected and selected.get("match_status") == "needs_confirmation":
                return {**item, "tmdb_id": None, "media_type": "", "matched_title": "", "matched_year": "", "poster_url": "", "match_status": "needs_confirmation", "match_reason": selected.get("match_reason") or "版本待确认", "match_candidates": selected.get("match_candidates") or []}
            if selected and selected.get("match_status") == "matched":
                return {**item, "tmdb_id": selected["tmdb_id"], "media_type": selected["media_type"], "matched_title": selected["title"], "matched_year": selected.get("year") or "", "poster_url": selected.get("poster_url") or "", "rating": selected.get("rating"), "match_status": "matched", "match_reason": selected.get("match_reason") or ""}
        if existing and existing.get("tmdb_id"):
            needs_canonical = existing.get("matched_title") == existing.get("title") or not str(existing.get("matched_year") or "").strip()
            return await self.canonical_match_for_existing(existing, image_base) if needs_canonical else None
        return await self.match_channel_message(item, image_base, priority=0 if subscribed else (1 if item.get('_live', True) else 3))

    async def store_synced_message(self, channel_id, item, image_base, live):
        mid = int(item.get('id') or 0)
        existing = await asyncio.to_thread(self.CHANNEL_DB.get_message, channel_id, mid)
        if existing and not existing['tmdb_id']:
            raw, evidence = self.channel_message_input(item)
            clean = self.clean_channel_title(raw).partition('\n')[0][:240]
            identity = (self.normalize_media_name(clean), clean, self.explicit_title_year(raw), evidence['episode'])
            if await asyncio.to_thread(self.CHANNEL_DB.ai_ref_matches, channel_id, mid, *identity):
                return
        matched = await self.match_synced_channel_message({**item, '_live': live}, existing, image_base)
        record = self.db_item_from_match(item, matched)
        if matched and matched.get('_ai_ticket'):
            record.update(_ai_ticket=matched['_ai_ticket'], _episode=matched['evidence']['episode'])
            if existing and existing['match_status'] == 'needs_confirmation' and not record.get('match_candidates'):
                record.update(match_status='', match_reason='')
        await asyncio.to_thread(self.CHANNEL_DB.upsert_message, channel_id, record)
        if record.get('_ai_ticket'):
            self.wake_ai_queue()

    def seed_mock_channel_database(self) -> None:
        for channel_id, channel in self.mock_channels().items():
            for item in channel.get("messages", []):
                if item.get("link"):
                    item = {**item, "link_type": "quark", "link_status": "ok", "matched_title": item.get("title"), "tmdb_id": item.get("tmdb_id") or None, "media_type": item.get("media_type") or "tv", "poster_url": item.get("poster_url") or "", "rating": item.get("rating")}
                    self.CHANNEL_DB.upsert_message(channel_id, item)
            self.CHANNEL_DB.update_sync(channel_id, oldest_message_id=min((int(x.get("id") or 0) for x in channel.get("messages", [])), default=0), newest_message_id=max((int(x.get("id") or 0) for x in channel.get("messages", [])), default=0), backfill_complete=True, last_sync_at=self.CHANNEL_DB.now(), last_error="")

    async def sync_channel_database(self, channel_ids: list[str]) -> None:
        if self.MOCK_DATA:
            await asyncio.to_thread(self.seed_mock_channel_database)
            return
        try:
            env = self.parse_user_env(await asyncio.to_thread((self.CONFIG_DIR / "horizon.env").read_text, encoding="utf-8"))
        except (OSError, UnicodeError) as exc:
            message = f"{type(exc).__name__}: {exc}"[:200]
            for channel_id in channel_ids:
                self.CHANNEL_DB.update_sync(channel_id, last_sync_at=self.CHANNEL_DB.now(), last_error=message)
            return
        api_id = (env.get("ENV_TG_API_ID") or "").strip(); api_hash = (env.get("ENV_TG_API_HASH") or "").strip()
        src = self.CONFIG_DIR / "tg_session.session"
        if not api_id.isdigit() or not api_hash or not src.exists():
            message = "视界 TG 登录配置或 session 不存在"
            for channel_id in channel_ids:
                self.CHANNEL_DB.update_sync(channel_id, last_sync_at=self.CHANNEL_DB.now(), last_error=message)
            return
        work_dir, local = await self.copy_tg_session_to_writable(src, "channel-database")
        from telethon import TelegramClient
        client = TelegramClient(str(local.with_suffix("")), int(api_id), api_hash, proxy=self.parse_tg_proxy(env), connection_retries=2, timeout=15)
        try:
            await asyncio.wait_for(client.connect(), timeout=30)
            if not await client.is_user_authorized(): raise RuntimeError("视界 TG 登录已失效")
            try:
                image_base = (env.get("ENV_TMDB_IMAGE_BASE_URL") or "https://image.tmdb.org/t/p").strip()
            except Exception: image_base = "https://image.tmdb.org/t/p"
            for channel_id in channel_ids:
                state = self.CHANNEL_DB.get_sync(channel_id); batch = 200
                try:
                    peer = int(channel_id) if re.fullmatch(r"-?\d+", channel_id) else channel_id
                    entity = await asyncio.wait_for(client.get_entity(peer), timeout=20)
                    entity_title = (getattr(entity, "title", None) or " ".join(x for x in (getattr(entity, "first_name", None), getattr(entity, "last_name", None)) if x) or "").strip()
                    entity_username = str(getattr(entity, "username", None) or "").strip()
                    self.CHANNEL_DB.update_sync(channel_id, title=entity_title, username=entity_username)
                    newest = await asyncio.wait_for(client.get_messages(entity, limit=50), timeout=20)
                    for message in newest:
                        item = self.summarize_message(message)
                        if not item.get("link"): continue
                        await self.store_synced_message(channel_id, item, image_base, True)
                    if state.get("backfill_complete"):
                        self.CHANNEL_DB.update_sync(channel_id, last_sync_at=self.CHANNEL_DB.now(), last_error="")
                        continue
                    cursor = int(state.get("oldest_message_id") or 0)
                    while True:
                        messages = [x async for x in client.iter_messages(entity, limit=batch, max_id=cursor)]
                        if not messages:
                            self.CHANNEL_DB.update_sync(channel_id, backfill_complete=True, last_sync_at=self.CHANNEL_DB.now(), last_error="")
                            break
                        for message in messages:
                            item = self.summarize_message(message)
                            if not item.get("link"): continue
                            await self.store_synced_message(channel_id, item, image_base, False)
                        oldest = min(int(getattr(message, "id", 0) or 0) for message in messages)
                        complete = len(messages) < batch
                        self.CHANNEL_DB.update_sync(channel_id, oldest_message_id=oldest, newest_message_id=max(int(getattr(message, "id", 0) or 0) for message in messages), stored_count=self.CHANNEL_DB.get_sync(channel_id).get("stored_count", 0), backfill_complete=complete, last_sync_at=self.CHANNEL_DB.now(), last_error="")
                        if complete: break
                        cursor = oldest
                except Exception as exc:
                    self.CHANNEL_DB.update_sync(channel_id, last_sync_at=self.CHANNEL_DB.now(), last_error=f"{type(exc).__name__}: {exc}"[:200])
        finally:
            try: await asyncio.wait_for(client.disconnect(), timeout=10)
            except Exception: pass
            await asyncio.to_thread(shutil.rmtree, work_dir, ignore_errors=True)

    def ensure_channel_db_sync(self, channel_ids: list[str]) -> None:
        # 节流:原来每次打开/切页签都新起一轮 TG 同步(连 TG+逐条入库匹配),
        # 与列表查询抢 DB 锁。定时监控每 5 分钟一轮,手动"立即检查"走独立入口。
        now = self.time.monotonic()
        if (self._channel_db_task is None or self._channel_db_task.done()) and now - self._channel_db_last_started >= 240:
            self._channel_db_last_started = now
            self._channel_db_task = asyncio.create_task(self.sync_channel_database(channel_ids))

    async def backfill_tmdb_names(self) -> None:
        """Repair canonical names for all IDs needing repair, once per TMDB identity."""
        cache_rows = await asyncio.to_thread(self.CHANNEL_DB.list_tmdb_name_cache)
        cached = {(str(row["media_type"]), int(row["tmdb_id"])): row for row in cache_rows}
        repair_ids = set(await asyncio.to_thread(self.CHANNEL_DB.list_tmdb_ids_needing_backfill))
        all_ids = await asyncio.to_thread(self.CHANNEL_DB.list_tmdb_ids)

        # Cached canonical names cheaply repair rows which are not marked stale.
        for identity, row in cached.items():
            if identity not in repair_ids:
                await asyncio.to_thread(self.CHANNEL_DB.save_tmdb_name_cache, identity[0], identity[1], row["title"], row.get("year") or "")

        # Force-refresh stale IDs even when a cache row exists. This is one TMDB
        # detail request per distinct type/ID, then one bulk SQLite update per ID.
        for media_type, tmdb_id in all_ids:
            identity = (media_type, tmdb_id)
            if identity in cached and identity not in repair_ids:
                continue
            try:
                payload, _ = await self.tmdb_request(f"{media_type}/{tmdb_id}", {"language": "zh-CN"})
                title = str((payload.get("title") if media_type == "movie" else payload.get("name")) or "").strip()
                release = payload.get("release_date") if media_type == "movie" else payload.get("first_air_date")
                year = str(release or "")[:4]
                if title:
                    await asyncio.to_thread(self.CHANNEL_DB.save_tmdb_name_cache, media_type, tmdb_id, title, year)
            except (self.HTTPException, KeyError, TypeError, ValueError):
                # Keep existing values when TMDB is unavailable or the item is gone.
                continue

    def ensure_tmdb_name_backfill(self) -> None:
        now = self.time.monotonic()
        if (self._tmdb_name_task is None or self._tmdb_name_task.done()) and now - self._tmdb_name_last_started >= 3600:
            self._tmdb_name_last_started = now
            self._tmdb_name_task = asyncio.create_task(self.backfill_tmdb_names())

    async def get_tg_channel_info(self, channel_ids: list[str]) -> dict[str, dict[str, Any]]:
        """5 分钟内存缓存 + 锁防并发连接;失败降级返回 error 状态。"""
        key = tuple(channel_ids)
        now = self.time.monotonic()
        if self._channel_cache["key"] == key and now - self._channel_cache["at"] < self._channel_cache["ttl"]:
            return self._channel_cache["data"]
        async with self._channel_lock:
            now = self.time.monotonic()
            if self._channel_cache["key"] == key and now - self._channel_cache["at"] < self._channel_cache["ttl"]:
                return self._channel_cache["data"]
            try:
                data = await self.fetch_tg_channels(channel_ids)
                ttl = self.CHANNEL_CACHE_TTL
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:200]
                logging.warning("TG 频道信息拉取失败,降级返回已有状态: %s", error)
                data = {
                    channel: {"title": "", "username": "", "messages": [],
                              "messages_total": 0, "status": "error", "error": error}
                    for channel in channel_ids
                }
                ttl = self.CHANNEL_ERROR_CACHE_TTL
            self._channel_cache.update({"key": key, "at": self.time.monotonic(), "ttl": ttl, "data": data})
            return data

    async def get_settings_data(self) -> dict[str, Any]:
        state = await asyncio.to_thread(self.read_phase1_state)
        stored = state.get("settings") if isinstance(state.get("settings"), dict) else {}
        stored = {key: value for key, value in stored.items() if key not in self.LEGACY_SETTING_KEYS}
        result = {**self.DEFAULT_SETTINGS, **stored}
        phase = state.get("preferences") if isinstance(state.get("preferences"), dict) else {}
        result["auto_transfer_enabled"] = bool(phase.get("auto_transfer_enabled", True))
        result["unlock_budget"] = int(phase.get("unlock_budget", 0) or 0)
        return {key: value for key, value in result.items() if key not in self.SENSITIVE_KEYS}

    async def get_channels_data(self) -> dict[str, dict[str, Any]]:
        if self.MOCK_DATA:
            data = self.mock_channels()
            self.ensure_channel_db_sync(list(data.keys()))
            self.ensure_tmdb_name_backfill()
            return data
        raw = await self.read_json_file("channel_state.json", {})
        state: dict[str, dict[str, Any]] = {}
        if isinstance(raw, dict):
            nested = raw.get("channels") if isinstance(raw.get("channels"), dict) else raw
            state = {str(k): v for k, v in nested.items() if isinstance(v, dict)}
        # 监控频道以 settings monitor_channels 为准,读不到时用 channel_state keys 兜底
        try:
            channel_ids = self.parse_channel_list((await self.get_settings_data()).get("monitor_channels"))
        except Exception as exc:
            logging.warning("读取设置失败,频道列表用 channel_state 兜底: %s", exc)
            channel_ids = list(state.keys())
        if not channel_ids:
            return {}
        merged: dict[str, dict[str, Any]] = {}
        for channel in channel_ids:
            entry = dict(state.get(channel) or {})
            sync = self.CHANNEL_DB.get_sync(channel)
            # Prefer the entity metadata persisted during TG sync, then plugin state, then ID.
            entry["title"] = str(sync.get("title") or entry.get("title") or channel)
            entry["username"] = str(sync.get("username") or entry.get("username") or "")
            entry["messages"] = []
            entry["messages_total"] = int(sync.get("stored_count") or 0)
            entry.setdefault("status", "online" if entry.get("title") else "unknown")
            entry.setdefault("last_message_id", None)
            entry.setdefault("checked_at", None)
            merged[channel] = entry
        self.ensure_channel_db_sync(list(merged.keys()))
        self.ensure_tmdb_name_backfill()
        return merged

