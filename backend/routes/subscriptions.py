"""subscriptions 路由（独立版适配器，只做翻译，业务在 core/app）。"""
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


@router.get("/api/subscriptions")
async def get_subscriptions(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    async with svc._SETTINGS_LOCK:
        current = await svc.get_settings_data()
        _, entries = await svc.load_canonical_subscriptions(current)
        ids = [int(entry["tmdb_id"]) for entry in entries if int(entry.get("tmdb_id") or 0) > 0]
        info = await asyncio.to_thread(svc.CHANNEL_DB.media_info_by_tmdb_ids, ids) if ids else {}
        items = []
        for entry in entries:
            item = dict(entry)
            found = info.get(int(entry.get("tmdb_id") or 0)) or {}
            for field in ("poster_url", "year", "rating"):
                if not item.get(field) and found.get(field):
                    item[field] = found[field]
            item["media_label"] = "剧集" if entry.get("media_type") == "tv" else "电影" if entry.get("media_type") == "movie" else ""
            items.append(item)
        return {"items": items}


@router.post("/api/subscriptions")
async def add_subscription(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    title = str(body.get("title", "")).strip() if isinstance(body, dict) else ""
    try:
        tmdb_id = int(body.get("tmdb_id") or 0) if isinstance(body, dict) else 0
    except (TypeError, ValueError):
        tmdb_id = 0
    media_type = str(body.get("media_type") or "") if isinstance(body, dict) else ""
    if not title or "\n" in title or "\r" in title:
        raise HTTPException(status_code=400, detail="请提供单行订阅名称")
    if media_type not in {"movie", "tv"}:
        media_type = ""
    async with svc._SETTINGS_LOCK:
        current = await svc.get_settings_data()
        state, entries = await svc.load_canonical_subscriptions(current)
        exists = any(
            (tmdb_id > 0 and int(entry.get("tmdb_id") or 0) == tmdb_id)
            or (tmdb_id <= 0 and not entry.get("tmdb_id") and svc.normalize_subscription_title(entry["title"]) == svc.normalize_subscription_title(title))
            for entry in entries
        )
        if not exists:
            entry: dict[str, Any] = {"title": title, "tmdb_id": tmdb_id or None, "media_type": media_type or None}
            if isinstance(body, dict):
                if str(body.get("poster_url") or "").strip():
                    entry["poster_url"] = str(body["poster_url"]).strip()
                if str(body.get("year") or "").strip():
                    entry["year"] = str(body["year"]).strip()[:4]
                if body.get("rating") is not None:
                    entry["rating"] = body["rating"]
            entries.append(entry)
        _, entries = await svc.save_canonical_subscriptions(state, entries, current)
        return {"added": not exists, "tmdb_id": tmdb_id or None, "items": entries}


@router.delete("/api/subscriptions")
async def remove_subscription(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    title = str(body.get("title", "")).strip() if isinstance(body, dict) else ""
    try:
        tmdb_id = int(body.get("tmdb_id") or 0) if isinstance(body, dict) else 0
    except (TypeError, ValueError):
        tmdb_id = 0
    if not title and not tmdb_id:
        raise HTTPException(status_code=400, detail="请提供要移除的订阅剧名或 TMDB ID")
    async with svc._SETTINGS_LOCK:
        current = await svc.get_settings_data()
        state, entries = await svc.load_canonical_subscriptions(current)
        if tmdb_id > 0:
            updated = [entry for entry in entries if int(entry.get("tmdb_id") or 0) != tmdb_id]
        else:
            normalized = svc.normalize_subscription_title(title)
            updated = [entry for entry in entries if svc.normalize_subscription_title(entry["title"]) != normalized]
        _, updated = await svc.save_canonical_subscriptions(state, updated, current)
        return {"removed": len(entries) != len(updated), "removed_tmdb_id": tmdb_id or None, "items": updated}


@router.get("/api/discover")
async def discover(
    request: Request,
    media_type: str = "movie",
    genre: str = "",
    region: str = "",
    year: str = "",
    sort_by: str = "popularity.desc",
    page: int = 1,
svc=Depends(get_services)):
    svc.require_auth(request)
    if media_type not in {"movie", "tv"}:
        raise HTTPException(status_code=400, detail="媒体类型无效")
    if sort_by not in {"popularity.desc", "vote_average.desc", "release_date.desc", "first_air_date.desc"}:
        sort_by = "popularity.desc"
    if media_type == "tv" and sort_by == "release_date.desc":
        sort_by = "first_air_date.desc"
    params: dict[str, Any] = {
        "language": "zh-CN", "page": max(1, min(page, 500)),
        "sort_by": sort_by, "include_adult": "false",
    }
    if genre:
        params["with_genres"] = genre
    if region:
        if media_type == "movie":
            params["region"] = region
            params["with_origin_country"] = region
        else:
            params["with_origin_country"] = region
    if year.isdigit() and len(year) == 4:
        params["primary_release_year" if media_type == "movie" else "first_air_date_year"] = year
    payload, image_base = await svc.tmdb_request(f"discover/{media_type}", params)
    items = svc.normalize_tmdb_results({**payload, "results": [dict(x, media_type=media_type) for x in payload.get("results", [])]}, image_base)
    return {"source": "TMDB", "mode": "discover", "total": int(payload.get("total_results", len(items)) or 0), "page": page, "items": items}


@router.get("/api/discover/genres")
async def discover_genres(request: Request, media_type: str = "movie", svc=Depends(get_services)):
    svc.require_auth(request)
    if media_type not in {"movie", "tv"}:
        raise HTTPException(status_code=400, detail="媒体类型无效")
    payload, _ = await svc.tmdb_request(f"genre/{media_type}/list", {"language": "zh-CN"})
    return {"items": payload.get("genres", [])}


@router.get("/api/discover/search")
async def discover_search(request: Request, q: str = "", media_type: str = "multi", svc=Depends(get_services)):
    svc.require_auth(request)
    query = q.strip()
    if not query:
        raise HTTPException(status_code=400, detail="请输入搜索关键词")
    if len(query) > 100:
        raise HTTPException(status_code=400, detail="搜索关键词不能超过 100 个字符")
    path = "search/multi" if media_type == "multi" else f"search/{media_type}"
    if media_type not in {"multi", "movie", "tv"}:
        raise HTTPException(status_code=400, detail="媒体类型无效")
    payload, image_base = await svc.tmdb_request(
        path, {"query": query, "include_adult": "false", "language": "zh-CN", "page": 1},
    )
    items = svc.normalize_tmdb_results(payload, image_base)
    return {"source": "TMDB", "mode": "search", "query": query, "total": int(payload.get("total_results", len(items)) or 0), "items": items}


@router.get("/api/media-resources/search")
async def search_media_resources(request: Request, q: str = "", tmdb_id: int | None = None, media_type: str = "", svc=Depends(get_services)):
    svc.require_auth(request)
    channels_data = await svc.get_channels_data()
    svc.ensure_unmatched_tmdb_backfill()
    groups = await asyncio.to_thread(svc.CHANNEL_DB.search_resource_groups, q.strip(), list(channels_data), tmdb_id, 500, True)
    if media_type in {"movie", "tv"}:
        groups = [group for group in groups if group.get("media_type") in {None, "", media_type}]
    phase_state = await asyncio.to_thread(svc.read_phase1_state)
    ignored = set(str(x) for x in phase_state.get("ignored", []))
    for group in groups:
        group["items"] = [item for item in group["items"] if f"{item.get('channel_id')}:{item.get('message_id')}" not in ignored and (item.get("link_type") == "quark" or svc.supported_share_url(item.get("link") or ""))]
        group["share_count"] = len(group["items"])
    groups = [group for group in groups if group["share_count"]]
    return {"items": groups}


@router.get("/api/media/{media_type}/{media_id}")
async def media_detail(request: Request, media_type: str, media_id: int, svc=Depends(get_services)):
    svc.require_auth(request)
    if media_type not in {"movie", "tv"}:
        raise HTTPException(status_code=400, detail="媒体类型无效")
    payload, image_base = await svc.tmdb_request(
        f"{media_type}/{media_id}",
        {"language": "zh-CN", "append_to_response": "credits,recommendations"},
    )
    title = payload.get("title") if media_type == "movie" else payload.get("name")
    original_title = payload.get("original_title") if media_type == "movie" else payload.get("original_name")
    release_date = payload.get("release_date") if media_type == "movie" else payload.get("first_air_date")
    credits = payload.get("credits") if isinstance(payload.get("credits"), dict) else {}
    cast = [
        {
            "name": str(person.get("name") or "").strip(),
            "character": str(person.get("character") or "").strip(),
            "profile_url": svc.tmdb_image_url(person.get("profile_path"), image_base),
        }
        for person in (credits.get("cast") or [])[:12]
        if isinstance(person, dict) and str(person.get("name") or "").strip()
    ]
    crew = [
        {
            "name": str(person.get("name") or "").strip(),
            "job": str(person.get("job") or "").strip(),
            "profile_url": svc.tmdb_image_url(person.get("profile_path"), image_base),
        }
        for person in (credits.get("crew") or [])
        if isinstance(person, dict) and person.get("job") in {"Director", "Creator"}
        and str(person.get("name") or "").strip()
    ][:4]
    creators = [
        {"name": str(person.get("name") or "").strip(), "job": "主创",
         "profile_url": svc.tmdb_image_url(person.get("profile_path"), image_base)}
        for person in (payload.get("created_by") or [])
        if isinstance(person, dict) and str(person.get("name") or "").strip()
    ]
    recommendations_payload = payload.get("recommendations") if isinstance(payload.get("recommendations"), dict) else {}
    recommendations = svc.normalize_tmdb_results(
        {**recommendations_payload,
         "results": [dict(x, media_type=media_type) for x in recommendations_payload.get("results", []) if isinstance(x, dict)]},
        image_base,
    )[:12]
    countries = [
        str(item.get("name") or "").strip()
        for item in (payload.get("production_countries") or [])
        if isinstance(item, dict) and str(item.get("name") or "").strip()
    ]
    runtime = payload.get("runtime")
    if not runtime and isinstance(payload.get("episode_run_time"), list) and payload["episode_run_time"]:
        runtime = payload["episode_run_time"][0]
    return {
        "tmdb_id": payload.get("id"), "media_type": media_type,
        "media_label": "电影" if media_type == "movie" else "剧集",
        "title": title or "", "original_title": str(original_title or "").strip(),
        "year": str(release_date or "")[:4], "release_date": str(release_date or ""),
        "rating": payload.get("vote_average"), "vote_count": payload.get("vote_count"),
        "overview": payload.get("overview") or "", "tagline": str(payload.get("tagline") or "").strip(),
        "poster_url": svc.tmdb_image_url(payload.get("poster_path"), image_base),
        "backdrop_url": svc.tmdb_image_url(payload.get("backdrop_path"), image_base),
        "genres": payload.get("genres", []), "seasons": payload.get("seasons", []),
        "next_episode_to_air": payload.get("next_episode_to_air"),
        "last_episode_to_air": payload.get("last_episode_to_air"),
        "number_of_episodes": payload.get("number_of_episodes"),
        "number_of_seasons": payload.get("number_of_seasons"),
        "status": str(payload.get("status") or "").strip(),
        "runtime": runtime, "countries": countries,
        "original_language": str(payload.get("original_language") or "").strip(),
        "cast": cast, "crew": creators + crew,
        "recommendations": recommendations,
    }


@router.get("/api/calendar")
async def calendar(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    start = datetime.now().date()
    end = start + timedelta(days=30)
    payload, image_base = await svc.tmdb_request(
        "discover/tv", {
            "language": "zh-CN", "sort_by": "popularity.desc", "page": 1,
            "air_date.gte": start.isoformat(), "air_date.lte": end.isoformat(),
            "with_status": "0|1|2|3|4|5", "include_null_first_air_dates": "false",
        },
    )
    items = svc.normalize_tmdb_results({**payload, "results": [dict(x, media_type="tv") for x in payload.get("results", [])]}, image_base)
    # TMDB discover does not return an episode calendar. Only entries with a real
    # next_episode_to_air date from detail are emitted, avoiding fabricated dates.
    async def get_airdate(item: dict[str, Any]) -> dict[str, Any] | None:
        try:
            detail, _ = await svc.tmdb_request(f"tv/{int(item['tmdb_id'])}", {"language": "zh-CN"})
        except HTTPException:
            return None
        episode = detail.get("next_episode_to_air")
        date = str((episode or {}).get("air_date") or "")
        if not date or not (start.isoformat() <= date <= end.isoformat()):
            return None
        return {**item, "air_date": date, "episode_name": (episode or {}).get("name") or "", "season_number": (episode or {}).get("season_number"), "episode_number": (episode or {}).get("episode_number")}
    gathered: list[dict[str, Any]] = []
    for offset in range(0, min(len(items), 30), 6):
        group = await asyncio.gather(*(get_airdate(x) for x in items[offset:offset + 6]))
        gathered.extend(x for x in group if x)
    return {"start": start.isoformat(), "end": end.isoformat(), "items": sorted(gathered, key=lambda x: (x["air_date"], x["title"]))}


@router.get("/api/emby/missing/{media_type}/{media_id}")
async def emby_missing(request: Request, media_type: str, media_id: int, svc=Depends(get_services)):
    svc.require_auth(request)
    return await svc.get_emby_missing_data(media_type, media_id)


