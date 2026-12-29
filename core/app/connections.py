"""connections（core/app 用例服务，P0.5 从 backend/main.py 下沉，行为零变化）。"""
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


class ConnectionsMixin:
    def connections_public(self, env: dict[str, str]) -> dict[str, Any]:
        base, emby_key, user_id = self.emby_settings_from_env(env)
        return {
            "emby_host": base,
            "emby_api_key": "",
            "emby_api_key_configured": bool(emby_key),
            "emby_user_id": user_id,
            "tmdb_api_key": "",
            "tmdb_api_key_configured": bool(str(env.get("ENV_TMDB_API_KEY") or "").strip()),
            "tmdb_api_base_url": (env.get("ENV_TMDB_API_BASE_URL") or "https://api.themoviedb.org/3").strip(),
            "tmdb_image_base_url": (env.get("ENV_TMDB_IMAGE_BASE_URL") or "https://image.tmdb.org/t/p").strip(),
            "tmdb_language": (env.get("ENV_TMDB_LANGUAGE") or "zh-CN").strip(),
            "tmdb_region": (env.get("ENV_TMDB_REGION") or "CN").strip(),
        }

    def load_ttd_connection(self) -> dict[str, Any]:
        try:
            data = json.loads(self.TTD_CONNECTION_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_ttd_connection(self, data: dict[str, Any]) -> None:
        self.TTD_CONNECTION_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.TTD_CONNECTION_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(self.TTD_CONNECTION_FILE)

    def ttd_public(self, conn: dict[str, Any]) -> dict[str, Any]:
        return {
            "connected": bool(conn.get("connected")),
            "base_url": str(conn.get("base_url") or ""),
            "username": str(conn.get("username") or ""),
            "last_sync_at": conn.get("last_sync_at") or "",
            "synced": conn.get("synced") or [],
            "last_error": str(conn.get("last_error") or ""),
        }

    def ttd_sync_updates(self, env_items: dict[str, str], tmdb_cfg: dict[str, Any],
                         emby_users: list[dict[str, Any]], current_env: dict[str, str]) -> tuple[dict[str, str], list[str]]:
        """把 TTD 的配置映射到视界 horizon.env；只同步有值的项。"""
        updates: dict[str, str] = {}
        synced: list[str] = []

        def put(env_key: str, value: Any, label: str) -> None:
            text = str(value or "").strip()
            if text:
                updates[env_key] = text
                if label not in synced:
                    synced.append(label)

        cfg = tmdb_cfg.get("config") if isinstance(tmdb_cfg.get("config"), dict) else {}
        put("ENV_TMDB_API_KEY", cfg.get("api_key") or env_items.get("ENV_TMDB_API_KEY"), "TMDB")
        put("ENV_TMDB_API_BASE_URL", cfg.get("api_base_url") or env_items.get("ENV_TMDB_API_BASE_URL"), "TMDB")
        put("ENV_TMDB_IMAGE_BASE_URL", cfg.get("image_base_url") or env_items.get("ENV_TMDB_IMAGE_BASE_URL"), "TMDB")
        put("EMBY_HOST", env_items.get("EMBY_HOST") or env_items.get("ENV_115_ORGANIZE_STRM_EMBY_HOST")
            or env_items.get("DASHBOARD_EMBY_HOST"), "Emby")
        put("EMBY_API_KEY", env_items.get("EMBY_API_KEY") or env_items.get("ENV_115_ORGANIZE_STRM_EMBY_API_KEY")
            or env_items.get("DASHBOARD_EMBY_API_KEY"), "Emby")
        user_ids = [str(u.get("UserId") or "") for u in emby_users if isinstance(u, dict) and u.get("UserId")]
        if user_ids:
            current = str(current_env.get("ENV_EMBY_USER_ID") or "").strip()
            put("ENV_EMBY_USER_ID", current if current in user_ids else user_ids[0], "Emby")
        put("ENV_115_COOKIES", env_items.get("ENV_115_COOKIES"), "115 Cookie")
        put("ENV_TG_API_ID", env_items.get("ENV_TG_API_ID"), "TG API")
        put("ENV_TG_API_HASH", env_items.get("ENV_TG_API_HASH"), "TG API")
        return updates, synced

    async def ttd_fetch_and_sync(self, conn: dict[str, Any]) -> dict[str, Any]:
        base = str(conn.get("base_url") or "").strip().rstrip("/")
        username = str(conn.get("username") or "").strip()
        password = str(conn.get("password") or "")
        if not base.startswith(("http://", "https://")) or not username or not password:
            raise self.HTTPException(status_code=422, detail="填 TTD 地址、用户名和密码")
        try:
            async with self.httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
                login = await client.post(f"{base}/api/login", json={"username": username, "password": password})
                if login.status_code in (401, 403):
                    raise self.HTTPException(status_code=422, detail="TTD 用户名或密码不正确")
                if login.status_code >= 400:
                    raise self.HTTPException(status_code=502, detail=f"TTD 登录失败（HTTP {login.status_code}）")
                try:
                    login_ok = (login.json() or {}).get("success")
                except ValueError:
                    login_ok = None
                if login_ok is False:
                    raise self.HTTPException(status_code=422, detail="TTD 用户名或密码不正确")
                env_resp = await client.get(f"{base}/api/env")
                if env_resp.status_code >= 400:
                    raise self.HTTPException(status_code=502, detail="TTD 配置读取失败，检查账号权限")
                env_items: dict[str, str] = {}
                sections = (env_resp.json() or {}).get("sections") or {}
                for items in sections.values():
                    for item in items or []:
                        if isinstance(item, dict) and item.get("key"):
                            env_items[str(item["key"])] = str(item.get("value") or "")
                tmdb_cfg: dict[str, Any] = {}
                tmdb_resp = await client.get(f"{base}/api/toolbox/tmdb/config")
                if tmdb_resp.status_code < 400:
                    tmdb_cfg = tmdb_resp.json() or {}
                emby_users: list[dict[str, Any]] = []
                users_resp = await client.get(f"{base}/api/emby/users")
                if users_resp.status_code < 400:
                    emby_users = (users_resp.json() or {}).get("data") or []
        except self.httpx.HTTPError:
            raise self.HTTPException(status_code=502, detail="连不上 TTD，检查地址和网络") from None
        current_env = await self.read_horizon_env()
        updates, synced = self.ttd_sync_updates(env_items, tmdb_cfg, emby_users, current_env)
        if not updates:
            raise self.HTTPException(status_code=422, detail="TTD 里没读到可同步的配置")
        await asyncio.to_thread(self.update_horizon_env, updates)
        conn = {**conn, "base_url": base, "username": username, "connected": True,
                "last_sync_at": datetime.now(timezone.utc).isoformat(), "synced": synced, "last_error": ""}
        await asyncio.to_thread(self.save_ttd_connection, conn)
        logging.info("TTD 同步完成 synced=%s", ",".join(synced))
        return self.ttd_public(conn)

    async def ttd_sync_worker(self) -> None:
        await asyncio.sleep(30)
        while True:
            conn = self.load_ttd_connection()
            if conn.get("connected"):
                try:
                    with self.WORKERS["ttd"].measure():
                        await self.ttd_fetch_and_sync(conn)
                except Exception as exc:  # 自动同步失败不影响视界运行
                    detail = exc.detail if isinstance(exc, self.HTTPException) else type(exc).__name__
                    logging.warning("TTD 自动同步失败: %s", detail)
                    conn["last_error"] = str(detail)
                    try:
                        self.save_ttd_connection(conn)
                    except OSError:
                        pass
            await asyncio.sleep(6 * 3600)

    def _cd2_test_state_file(self) -> Path:
        return self.CD2_TOKEN_FILE.with_suffix(".test.json")

    def _read_cd2_test_state(self) -> dict[str, Any]:
        try:
            return json.loads(self._cd2_test_state_file().read_text(encoding="utf-8"))
        except Exception:
            return {}

    def canonical_subscription_entries(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        seen: set[tuple[str, int]] = set()
        raw_entries = state.get("subscriptions", [])
        if not isinstance(raw_entries, list):
            return entries
        for raw in raw_entries:
            if not isinstance(raw, dict):
                continue
            title = str(raw.get("title") or "").strip()
            if not title:
                continue
            try:
                tmdb_id = int(raw.get("tmdb_id") or 0)
            except (TypeError, ValueError):
                tmdb_id = 0
            normalized = self.normalize_subscription_title(title)
            key = (normalized, tmdb_id)
            if not normalized or key in seen:
                continue
            entry: dict[str, Any] = {"title": title, "tmdb_id": tmdb_id or None, "media_type": raw.get("media_type") if raw.get("media_type") in {"movie", "tv"} else None}
            if str(raw.get("poster_url") or "").strip():
                entry["poster_url"] = str(raw["poster_url"]).strip()
            if str(raw.get("year") or "").strip():
                entry["year"] = str(raw["year"]).strip()[:4]
            if raw.get("rating") is not None:
                try:
                    entry["rating"] = float(raw["rating"])
                except (TypeError, ValueError):
                    pass
            entries.append(entry)
            seen.add(key)
        return entries

