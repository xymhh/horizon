"""search_transfer（core/app 用例服务，P0.5 从 backend/main.py 下沉，行为零变化）。"""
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


class SearchTransferMixin:
    def re0_resource_rows(self, payload: Any) -> list[dict[str, Any]]:
        """Normalize common resource response envelopes while retaining provider fields."""
        if isinstance(payload, list):
            return [row for row in payload if isinstance(row, dict)]
        if not isinstance(payload, dict):
            return []
        for key in ("items", "resources", "results", "candidates", "data", "list"):
            value = payload.get(key)
            if isinstance(value, list):
                rows = [row for row in value if isinstance(row, dict)]
                if rows:
                    return rows
            if isinstance(value, dict):
                rows = re0_resource_rows(value)
                if rows:
                    return rows
        return []

    def normalize_re0_resource(self, item: dict[str, Any]) -> dict[str, Any]:
        base_title = str(item.get("title") or item.get("name") or item.get("file_name") or item.get("resource_name") or "未命名资源")
        remark = str(item.get("remark") or item.get("message_text") or "").strip()
        title = remark or base_title
        raw_points = item.get("unlock_points", item.get("points", item.get("cost_points", item.get("required_points", item.get("price_points")))))
        try:
            points = max(0, int(raw_points)) if raw_points is not None else None
        except (TypeError, ValueError):
            points = None
        unlocked = any(
            item.get(key) is True or str(item.get(key) or "").strip().casefold() in {"1", "true", "yes", "unlocked", "free"}
            for key in ("unlocked", "is_unlocked", "already_unlocked", "free", "is_free")
        )
        if points == 0:
            unlocked = True
        episode = item.get("episode") if isinstance(item.get("episode"), dict) else {}
        episode_range = item.get("episode_range") or item.get("episodes") or item.get("episode_text") or item.get("episode_label") or episode.get("source_text") or ""
        raw_size = item.get("size") or item.get("total_size") or item.get("file_size") or 0
        if isinstance(raw_size, str):
            match = re.fullmatch(r"\s*([0-9.]+)\s*([KMGT]?B?|G|M|K)?\s*", raw_size, re.I)
            if match:
                factor = {"": 1, "B": 1, "K": 1024, "KB": 1024, "M": 1024**2, "MB": 1024**2, "G": 1024**3, "GB": 1024**3, "T": 1024**4, "TB": 1024**4}.get((match.group(2) or "").upper(), 1)
                size = int(float(match.group(1)) * factor)
            else:
                size = 0
        else:
            size = raw_size
        return {
            **item,
            "id": str(item.get("candidate_item_id") or item.get("id") or item.get("item_id") or item.get("item_key") or item.get("slug") or item.get("share_url") or title),
            "source": "re0",
            "provider": "夸克" if str(item.get("pan_type") or "").strip() in {"quark", "夸克", "夸克网盘"} else "115",
            "title": title,
            "episode_range": episode_range,
            "size": size,
            "points": points,
            "unlocked": unlocked,
            "date": item.get("published_at") or item.get("date") or "",
            "share_url": item.get("share_url") or item.get("url") or item.get("share_link") or "",
            "slug": item.get("slug") or "",
            "page_url": f"https://re0.me/resource/{item.get('slug')}" if item.get("slug") else "",
            "candidate_item_id": item.get("candidate_item_id") or item.get("item_id") or item.get("id"),
        }

    def hdhaven_login_error(self, result: dict[str, Any]) -> str:
        """登录失败说人话；502 会被隧道换成通用错误页，调用方改用 422/409。"""
        if result.get("pending"):
            return "hdhaven 登录验证超时，还在后台处理，等一会儿再点，或改填 Cookie"
        error = str(result.get("error") or "")
        if "session limit" in error:
            return "hdhaven 登录浏览器会话被占用，等几分钟再试，或改填 Cookie"
        if "600010" in error or "人机验证" in error:
            return "hdhaven 人机验证没通过，改填 Cookie 登录"
        return error or "hdhaven 登录验证失败，请改用 Cookie 登录"

    async def channel_params(self, site: str = "", force_hdhaven: bool = False) -> dict[str, Any]:
        """视界自己的渠道凭据；只有 hdhaven 搜索/转存才经内嵌浏览器换 Cookie，
        不能让 hdhaven 登录失败连带 dian115 搜索一起报错。"""
        params = await asyncio.to_thread(self.site_channels.load_credentials, self.CREDENTIALS_FILE)
        if site == "gying" and not str(params.get("gying_cookie") or "").strip():
            username = str(params.get("gying_username") or "").strip()
            password = str(params.get("gying_password") or "")
            if username and password:
                cookie = await asyncio.to_thread(self.gying.login, username, password)
                params["gying_cookie"] = cookie
                await asyncio.to_thread(self.site_channels.save_credentials, self.CREDENTIALS_FILE, {"gying_cookie": cookie})
        if site == "hdhaven" and (force_hdhaven or not str(params.get("hdhaven_cookie") or "").strip()):
            username = str(params.get("hdhaven_username") or "").strip()
            password = str(params.get("hdhaven_password") or "")
            if username and password:
                result = await self.hdhaven_login.get_cookie(
                    username, password, force=force_hdhaven, wait_seconds=45,
                    solver_url=str(params.get("hdhaven_turnstile_solver_url") or ""),
                    solver_key=str(params.get("hdhaven_turnstile_solver_key") or ""),
                )
                if result.get("ok") and result.get("cookie"):
                    params["hdhaven_cookie"] = result["cookie"]
                    # 回写落盘，重启后不用重新过人机验证。
                    await asyncio.to_thread(self.site_channels.save_credentials, self.CREDENTIALS_FILE, {"hdhaven_cookie": result["cookie"]})
                elif result.get("pending"):
                    raise self.HTTPException(status_code=409, detail=self.hdhaven_login_error(result))
                else:
                    raise self.HTTPException(status_code=422, detail=self.hdhaven_login_error(result))
        return params

    async def receive_to_115(self, share_url: str, password: str = "", *, title: str = "",
                             tmdb_id: int = 0, media_type: str = "", year: str = "") -> dict[str, Any]:
        env = await self.read_horizon_env()
        cookie = str(env.get("ENV_115_COOKIES") or "").strip()
        headers = {"Cookie": cookie, "User-Agent": "Mozilla/5.0", "Referer": "https://115.com/"}
        async with self.httpx.AsyncClient(timeout=20, headers=headers) as client:
            folder_id = await self.resolve_115_upload_folder_id(env, client)
        rename_file = None
        if title and tmdb_id > 0:
            season_hint = self.parse_title_season(title)

            def rename_file(name: str, folder_path: str) -> str:
                # Same basic rename as the Quark download path: 剧名 (年份)
                # {tmdb-id} SxxExx, so TTD can organise it. Non-video files
                # and unparseable episodes keep their original names.
                if Path(name).suffix.lower() not in self.VIDEO_SUFFIXES:
                    return ""
                season, episode = self.parse_resolved_episode_file(
                    {"name": name, "path": folder_path}, season_hint)
                if media_type == "tv" and episode <= 0:
                    return ""
                return self.format_media_filename(
                    title, year, tmdb_id,
                    season if media_type == "tv" else 0,
                    episode if media_type == "tv" else 0,
                    Path(name).suffix)
        wrap_folder_name = ""
        if rename_file is not None:
            safe_title = re.sub(r'[<>:\"/\\\\|?*\\x00-\\x1f]+', " ", title)
            safe_title = re.sub(r"\\s+", " ", safe_title).strip(" .")
            wrap_folder_name = f"{safe_title} ({year}) {{tmdb-{tmdb_id}}}" if year else f"{safe_title} {{tmdb-{tmdb_id}}}"
        return await asyncio.to_thread(
            self.site_channels.receive_115_share, cookie, share_url, password, folder_id,
            rename_file=rename_file, wrap_folder_name=wrap_folder_name,
        )

    def normalize_site_resource(self, item: dict[str, Any], site: str) -> dict[str, Any]:
        remark = str(item.get("remark") or item.get("message_text") or "")
        points_match = re.search(r"需(\d+)积分", remark)
        points = int(points_match.group(1)) if points_match else 0
        ref_match = re.search(r"horizon-ref=([^\s·]+)", remark)
        ref = ref_match.group(1) if ref_match else ""
        unlocked = "已解锁" in remark or points == 0
        share_url = str(item.get("share_url") or item.get("url") or "")
        provider = self.supported_share_url(share_url)
        is_115 = provider == "115"
        is_quark = provider == "夸克"
        episode = item.get("episode") if isinstance(item.get("episode"), dict) else {}
        normalized = self.normalize_re0_resource(item)
        normalized.update({
            "title": str(item.get("title") or item.get("name") or "未命名资源"),
            "id": f"{site}:{ref}" if ref else str(item.get("item_key") or share_url),
            "source": site,
            "provider": provider or str(item.get("provider") or "115"),
            "points": points,
            "unlocked": unlocked and (is_115 or is_quark),
            "ref": ref,
            "share_url": share_url if (is_115 or is_quark) else "",
            "page_url": str(item.get("page_url") or ("" if (is_115 or is_quark) else share_url)),
            "password": str(item.get("password") or ""),
            "episode_range": episode.get("source_text") or normalized.get("episode_range") or "",
            "remark": remark,
        })
        return normalized

