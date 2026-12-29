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

