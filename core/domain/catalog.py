"""TMDB 结果归一化，自 backend/main.py 原样迁入。"""
from __future__ import annotations

import re
from typing import Any


def tmdb_image_url(path: Any, image_base: str) -> str:
    value = str(path or "").strip()
    if not value:
        return ""
    if value.startswith(("https://", "http://")):
        return value
    base = image_base.rstrip("/")
    if not re.search(r"/w(?:\d+|original)$", base):
        base += "/w500"
    return base + (value if value.startswith("/") else f"/{value}")


def normalize_tmdb_results(payload: Any, image_base: str) -> list[dict[str, Any]]:
    results = payload.get("results", []) if isinstance(payload, dict) else []
    items: list[dict[str, Any]] = []
    for item in results if isinstance(results, list) else []:
        if not isinstance(item, dict):
            continue
        media_type = item.get("media_type")
        if media_type not in {"movie", "tv"}:
            if media_type:
                # search/multi 的 person 等非影视结果不能按 name 猜成剧集，
                # 否则音乐帖会匹配到人物 ID，每小时 TMDB 404。
                continue
            if item.get("title") is not None:
                media_type = "movie"
            elif item.get("name") is not None:
                media_type = "tv"
            else:
                continue
        ident = item.get("id")
        if isinstance(ident, bool) or not isinstance(ident, int) or ident <= 0:
            continue
        title = str((item.get("title") if media_type == "movie" else item.get("name")) or "").strip()
        if not title:
            title = str(item.get("name") or item.get("title") or "").strip()
        if not title:
            continue
        release_date = item.get("release_date") if media_type == "movie" else item.get("first_air_date")
        items.append({
            "id": ident,
            "tmdb_id": ident,
            "title": title,
            "year": str(release_date or "")[:4],
            "media_type": media_type,
            "media_label": "电影" if media_type == "movie" else "剧集",
            "poster_url": tmdb_image_url(item.get("poster_path"), image_base),
            "rating": item.get("vote_average"),
            "vote_count": item.get("vote_count"),
            "genre_ids": item.get("genre_ids") if isinstance(item.get("genre_ids"), list) else [],
            "original_title": item.get("original_title") or item.get("original_name") or "",
        })
    return items
