"""discover 路由（独立版适配器，只做翻译，业务在 core/app）。"""
from __future__ import annotations

import asyncio
import json
import logging
import glob
import hashlib
import hmac
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import unicodedata
import urllib.parse
import zipfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from backend.deps import get_services

router = APIRouter()


@router.get("/api/rankings")
async def rankings(request: Request, svc=Depends(get_services)):
    """榜单直连 TMDB。"""
    svc.require_auth(request)
    views = [
        ("trending_day", "今日趋势", "trending/all/day"),
        ("trending_week", "本周趋势", "trending/all/week"),
        ("movie_popular", "热门电影", "movie/popular"),
        ("tv_popular", "热门剧集", "tv/popular"),
        ("movie_top", "电影高分", "movie/top_rated"),
        ("tv_top", "剧集高分", "tv/top_rated"),
    ]
    out_views = []
    for view_id, label, path in views:
        try:
            payload, image_base = await svc.tmdb_request(path, {"language": "zh-CN", "page": 1})
        except HTTPException:
            continue
        items = []
        for index, raw in enumerate(payload.get("results") or []):
            if not isinstance(raw, dict):
                continue
            media_type = raw.get("media_type") or ("movie" if raw.get("title") else "tv")
            if media_type not in {"movie", "tv"}:
                continue
            title = str(raw.get("title") or raw.get("name") or "").strip()
            if not title:
                continue
            items.append({
                "id": raw.get("id"), "tmdb_id": raw.get("id"), "title": title,
                "year": str(raw.get("release_date") or raw.get("first_air_date") or "")[:4],
                "rank": index + 1, "media_type": media_type,
                "media_label": "电影" if media_type == "movie" else "剧集",
                "poster_url": svc.tmdb_image_url(raw.get("poster_path"), image_base),
                "rating": raw.get("vote_average"),
            })
        if items:
            out_views.append({"id": view_id, "label": label, "total": len(items), "items": items})
    sources = [{"id": "tmdb", "label": "TMDB 趋势", "views": out_views}] if out_views else []
    return {"sources": sources, "error": None if sources else "TMDB 榜单暂时不可用"}


@router.get("/api/diagnostics")
async def diagnostics(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    handles = {"media": svc._TASK_WORKER, "download_scheduler": svc._DOWNLOAD_SCHEDULER_WORKER, "channels": svc._CHANNEL_AUTO_WORKER, "ttd": svc._TTD_SYNC_WORKER}
    return {
        "revision": svc.APP_REVISION,
        "sampled_at": datetime.now(timezone.utc).isoformat(),
        "workers": {
            key: {**operation.snapshot(), "running": handles[key] is not None and not handles[key].done()}
            for key, operation in svc.WORKERS.items()
        },
        "dependencies": {key: operation.snapshot() for key, operation in svc.DEPENDENCIES.items()},
        "tasks": await asyncio.to_thread(svc.CHANNEL_DB.active_task_summary),
        "ai_usage": await asyncio.to_thread(svc.ai_usage_snapshot),
    }


@router.get("/api/health")
async def health(svc=Depends(get_services)):
    return {"ok": True}


