"""subscriptions（core/app 用例服务，P0.5 从 backend/main.py 下沉，行为零变化）。"""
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


class SubscriptionsMixin:
    async def load_canonical_subscriptions(self, current: dict[str, Any] | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """订阅只按 TMDB ID 存取，不再有黑白名单关键字。"""
        state = await asyncio.to_thread(self.read_phase1_state)
        entries = self.canonical_subscription_entries(state)
        # 只读路径(频道列表每次请求都走这里)不要每次都回写状态文件。
        changed = state.get("subscriptions") != entries
        state["subscriptions"] = entries
        if isinstance(state.get("settings"), dict):
            cleaned = {key: value for key, value in state["settings"].items() if key not in self.LEGACY_SETTING_KEYS}
            changed = changed or cleaned != state["settings"]
            state["settings"] = cleaned
        if changed:
            await asyncio.to_thread(self.write_phase1_state, state)
        return state, entries

    async def save_canonical_subscriptions(self, 
        state: dict[str, Any], entries: list[dict[str, Any]], current: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        normalized = self.canonical_subscription_entries({"subscriptions": entries})
        state["subscriptions"] = normalized
        if isinstance(state.get("settings"), dict):
            state["settings"] = {key: value for key, value in state["settings"].items() if key not in self.LEGACY_SETTING_KEYS}
        await asyncio.to_thread(self.write_phase1_state, state)
        return {**self.DEFAULT_SETTINGS, **(state.get("settings") or {})}, normalized

    async def read_horizon_env(self) -> dict[str, str]:
        path = self.CONFIG_DIR / "horizon.env"
        try:
            content = await asyncio.to_thread(path.read_text, encoding="utf-8")
        except OSError as exc:
            raise self.HTTPException(status_code=503, detail="无法读取视界配置文件 horizon.env") from exc
        return self.parse_user_env(content)

    def emby_settings_from_env(self, env: dict[str, Any]) -> tuple[str, str, str]:
        """Read horizon.env names first, followed by compatible legacy aliases."""
        base = next((str(env.get(key) or "").strip() for key in (
            "EMBY_HOST", "ENV_EMBY_BASE_URL", "ENV_EMBY_URL",
            "ENV_115_ORGANIZE_STRM_EMBY_HOST", "ENV_115_ORGANIZE_STRM_EMBY_BASE_URL", "ENV_115_ORGANIZE_STRM_EMBY_URL",
        ) if str(env.get(key) or "").strip()), "").rstrip("/")
        api_key = next((str(env.get(key) or "").strip() for key in (
            "EMBY_API_KEY", "ENV_EMBY_API_KEY", "ENV_EMBY_TOKEN",
            "ENV_115_ORGANIZE_STRM_EMBY_API_KEY", "ENV_115_ORGANIZE_STRM_EMBY_TOKEN",
        ) if str(env.get(key) or "").strip()), "")
        user_id = next((str(env.get(key) or "").strip() for key in (
            "ENV_EMBY_USER_ID", "EMBY_USER_ID", "ENV_115_ORGANIZE_STRM_EMBY_USER_ID",
        ) if str(env.get(key) or "").strip()), "")
        return base, api_key, user_id

    async def tmdb_request(self, path: str, params: dict[str, Any] | None = None) -> tuple[dict[str, Any], str]:
        env = await self.read_horizon_env()
        api_key = (env.get("ENV_TMDB_API_KEY") or "").strip()
        if not api_key:
            raise self.HTTPException(status_code=503, detail="视界 horizon.env 未配置 ENV_TMDB_API_KEY")
        api_base = (env.get("ENV_TMDB_API_BASE_URL") or "https://api.themoviedb.org/3").strip().rstrip("/")
        image_base = (env.get("ENV_TMDB_IMAGE_BASE_URL") or "https://image.tmdb.org/t/p").strip()
        query = {**(params or {}), "api_key": api_key}
        language = (env.get("ENV_TMDB_LANGUAGE") or "").strip()
        if language and "language" in query:
            query["language"] = language
        region = (env.get("ENV_TMDB_REGION") or "").strip()
        if region and path.lstrip("/").startswith("discover/") and "region" not in query:
            query["region"] = region
        try:
            async with self.httpx.AsyncClient(timeout=15) as client:
                response = await client.get(f"{api_base}/{path.lstrip('/')}", params=query)
            if response.status_code >= 400:
                logging.warning("TMDB request failed with HTTP %s path=%s", response.status_code, path)
                raise self.HTTPException(status_code=502, detail="TMDB 暂时不可用，请稍后重试")
            payload = response.json()
            if not isinstance(payload, dict):
                raise self.HTTPException(status_code=502, detail="TMDB 返回的数据格式不正确")
            return payload, image_base
        except self.httpx.HTTPError as exc:
            # Do not log the request URL because TMDB's API key is sent in the query.
            logging.warning("TMDB request failed (%s)", type(exc).__name__)
            raise self.HTTPException(status_code=502, detail="连接 TMDB 失败，请稍后重试") from exc
        except ValueError as exc:
            raise self.HTTPException(status_code=502, detail="TMDB 返回的数据格式不正确") from exc

    def emby_web_url(self, env: dict[str, Any], item_id: Any) -> str:
        """Public Emby web link for an item; empty unless EMBY_WEB_URL is set.

        The API base is usually an internal container address, so it must never
        be handed to the browser as an "open in Emby" link.
        """
        web = next((str(env.get(key) or "").strip().rstrip("/") for key in (
            "EMBY_WEB_URL", "ENV_EMBY_WEB_URL",
        ) if str(env.get(key) or "").strip()), "")
        if not web or not str(item_id or "").strip():
            return ""
        return f"{web}/web/index.html#!/item?id={item_id}"

    async def get_emby_missing_data(self, media_type: str, media_id: int) -> dict[str, Any]:
        if media_type not in {"tv", "movie"}:
            return {"configured": False, "missing": [], "count": 0}
        # Horizon deployments commonly inject Emby credentials into the container
        # environment. Keep horizon.env compatibility while allowing runtime env vars
        # to provide the active connection settings.
        env = {**await self.read_horizon_env(), **self.environ}
        base, api_key, user_id = self.emby_settings_from_env(env)
        if not base or not api_key:
            return {"configured": False, "missing": [], "count": 0}
        headers = {"X-Emby-Token": api_key}
        try:
            async with self.httpx.AsyncClient(timeout=15, headers=headers) as client:
                item_type = "Series" if media_type == "tv" else "Movie"
                series_response = await client.get(
                    f"{base}/Items", params={"IncludeItemTypes": item_type, "Recursive": "true", "Fields": "ProviderIds", "Limit": 10000},
                )
                series_response.raise_for_status()
                series_items = series_response.json().get("Items", [])
                series = next((x for x in series_items if str((x.get("ProviderIds") or {}).get("Tmdb", "")) == str(media_id)), None)
                if media_type == "movie":
                    return {"configured": True, "matched": bool(series), "missing": [], "count": 0,
                            "present": [], "emby_item_id": (series or {}).get("Id") or "",
                            "emby_url": self.emby_web_url(env, (series or {}).get("Id"))}
                if series:
                    episode_response = await client.get(
                        f"{base}/Shows/{series['Id']}/Episodes", params={"Fields": "ParentIndexNumber,IndexNumber", "UserId": user_id},
                    )
                    episode_response.raise_for_status()
                    existing = {(int(x.get("ParentIndexNumber") or 0), int(x.get("IndexNumber") or 0)) for x in episode_response.json().get("Items", []) if x.get("IndexNumber") is not None}
                else:
                    existing = set()
            tmdb, _ = await self.tmdb_request(f"tv/{media_id}", {"language": "zh-CN"})
            last_aired = tmdb.get("last_episode_to_air") or {}
            aired_season = int(last_aired.get("season_number") or 0)
            aired_episode = int(last_aired.get("episode_number") or 0)
            missing = []
            transferable_missing = []
            for season in tmdb.get("seasons", []):
                season_number = int(season.get("season_number") or 0)
                episode_count = int(season.get("episode_count") or 0)
                if season_number <= 0:
                    continue
                for episode_number in range(1, episode_count + 1):
                    if (season_number, episode_number) in existing:
                        continue
                    transferable_missing.append({"season": season_number, "episode": episode_number})
                    if aired_season and (season_number, episode_number) > (aired_season, aired_episode):
                        continue
                    missing.append({"season": season_number, "episode": episode_number})
            present = [{"season": season_number, "episode": episode_number}
                       for season_number, episode_number in sorted(existing) if season_number > 0]
            return {"configured": True, "matched": bool(series), "missing": missing, "count": len(missing),
                    "transferable_missing": transferable_missing, "present": present,
                    "emby_item_id": (series or {}).get("Id") or "",
                    "emby_url": self.emby_web_url(env, (series or {}).get("Id"))}
        except (self.httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            logging.warning("Emby missing-episode lookup failed (%s)", type(exc).__name__)
            return {"configured": True, "missing": [], "count": 0, "error": "Emby 暂时不可用"}

