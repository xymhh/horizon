"""channel_actions 路由（独立版适配器，只做翻译，业务在 core/app）。"""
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


@router.get("/api/channel-transfers/{request_id}")
async def channel_transfer_status(request: Request, request_id: str, svc=Depends(get_services)):
    svc.require_auth(request)
    transfer = await asyncio.to_thread(svc.CHANNEL_DB.get_transfer_request, request_id)
    if not transfer:
        raise HTTPException(status_code=404, detail="找不到转存请求")
    observed = await svc.inspect_transfer_request(transfer)
    return {"request_id": request_id, **observed}


@router.post("/api/channel-actions")
async def channel_actions(request: Request, background: BackgroundTasks, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="操作内容不正确")
    channel_id = str(body.get("channel_id") or "")
    message_id = str(body.get("message_id") or "")
    action = str(body.get("action") or "")
    if not channel_id or not message_id:
        raise HTTPException(status_code=400, detail="缺少频道消息标识")
    state = await asyncio.to_thread(svc.read_phase1_state)
    key = f"{channel_id}:{message_id}"
    if action == "invalidate":
        deleted = await asyncio.to_thread(svc.CHANNEL_DB.delete_message, channel_id, int(message_id))
        return {"ok": True, "action": action, "deleted": deleted}
    if action == "transfer":
        message = await asyncio.to_thread(svc.CHANNEL_DB.get_message, channel_id, int(message_id))
        if not message:
            raise HTTPException(status_code=404, detail="找不到对应的频道消息")
        if message.get("match_status") == "needs_confirmation" or not message.get("tmdb_id"):
            requested = await asyncio.to_thread(svc.CHANNEL_DB.request_manual_transfer_confirmation, channel_id, int(message_id))
            if not requested:
                raise HTTPException(status_code=409, detail="该频道消息未订阅且没有可确认的同名版本")
            return {"ok": True, "action": action, "title": str(message.get("title") or ""), "queued": True, "status": "waiting", "message": "已加入待确认任务，选择 TMDB 版本后才会下载"}
        title = str(message.get("matched_title") or body.get("title") or message.get("title") or "").strip()
        url = str(message.get("link") or "").strip()
        if not title or not url:
            raise HTTPException(status_code=400, detail="频道消息缺少 TMDB 标题或分享链接")
        subscribed_versions = svc.subscribed_entries_for_title(title)
        message_tmdb_id = int(message.get("tmdb_id") or 0)
        matching_subscriptions = [entry for entry in subscribed_versions if int(entry.get("tmdb_id") or 0) == message_tmdb_id]
        if len(subscribed_versions) == 1 and message_tmdb_id != int(subscribed_versions[0].get("tmdb_id") or 0):
            subscribed = subscribed_versions[0]
            selected = await svc.candidate_from_tmdb_id(int(subscribed["tmdb_id"]), str(subscribed.get("media_type") or ""), "https://image.tmdb.org/t/p")
            if not selected:
                raise HTTPException(status_code=503, detail="无法读取订阅指定的 TMDB 版本，请稍后重试")
            message_tmdb_id = int(selected["tmdb_id"])
            title = str(selected["title"])
            message["matched_year"] = selected.get("year") or message.get("matched_year") or ""
        elif subscribed_versions and not matching_subscriptions:
            raise HTTPException(status_code=409, detail="该剧名的订阅 TMDB 版本与频道匹配结果不同，请先确认版本")
        async with svc._SETTINGS_LOCK:
            current = await svc.get_settings_data()
            subscription_state, entries = await svc.load_canonical_subscriptions(current)
            tmdb_id = message_tmdb_id
            if tmdb_id > 0:
                already_present = any(int(entry.get("tmdb_id") or 0) == tmdb_id for entry in entries)
            else:
                already_present = any(svc.normalize_subscription_title(entry["title"]) == svc.normalize_subscription_title(title) for entry in entries)
            if not already_present:
                entries.append({"title": title, "tmdb_id": tmdb_id or None, "media_type": message.get("media_type")})
            await svc.save_canonical_subscriptions(subscription_state, entries, current)
        # Gopeed share resolving routinely takes 30-60s (and longer on a
        # deadline retry). Holding the HTTP request open for it is what made
        # manual transfers die as "请求失败" while Gopeed itself was fine:
        # resolve + enqueue in the background and answer immediately.
        inflight_key = f"{url}|{tmdb_id}"
        if inflight_key not in svc._TRANSFER_INFLIGHT:
            svc._TRANSFER_INFLIGHT.add(inflight_key)

            async def _run_transfer() -> None:
                try:
                    if "pan.quark.cn/s/" in url and await asyncio.to_thread(svc.check_quark_link, url, str(message.get("extract_code") or "")) is False:
                        await asyncio.to_thread(svc.CHANNEL_DB.mark_link_invalid, channel_id, int(message_id))
                        logging.warning("频道转存夸克分享已失效 title=%s channel_id=%s message_id=%s", title, channel_id, message_id)
                        return
                    await svc.create_media_transfer_task(
                        source_url=url, title=title, tmdb_id=tmdb_id, media_type=str(message.get("media_type") or ""),
                        year=str(message.get("matched_year") or ""), season=svc.parse_title_season(str(message.get("title") or "")),
                        channel_id=channel_id, message_id=int(message_id), source="telegram",
                    )
                except Exception as exc:
                    logging.warning("频道转存后台处理失败 title=%s channel=%s channel_id=%s message_id=%s error=%s", title, svc.CHANNEL_DB.channel_label(channel_id), channel_id, message_id, getattr(exc, "detail", type(exc).__name__))
                finally:
                    svc._TRANSFER_INFLIGHT.discard(inflight_key)

            background.add_task(_run_transfer)
        return {"ok": True, "action": action, "title": title, "subscribed": True, "queued": True, "status": "queued", "message": "已加入转存队列，正在解析分享，稍后在任务页看进度"}
    if action not in {"ignore", "rematch"}:
        raise HTTPException(status_code=400, detail="不支持的频道消息操作")
    existing_message = await asyncio.to_thread(svc.CHANNEL_DB.get_message, channel_id, int(message_id))
    if not existing_message:
        raise HTTPException(status_code=404, detail="找不到对应的频道消息")
    if action == "ignore":
        ignored = set(str(x) for x in state.get("ignored", []))
        ignored.add(key)
        state["ignored"] = sorted(ignored)
    else:
        verified_tmdb_detail = False
        title = str(body.get("title") or "").strip()
        tmdb_id = body.get("tmdb_id")
        media_type = str(body.get("media_type") or "")
        if isinstance(tmdb_id, bool) or not isinstance(tmdb_id, int) or tmdb_id <= 0 or media_type not in {"movie", "tv"}:
            raise HTTPException(status_code=400, detail="重新匹配需要有效的 TMDB 结果")
        # User choices and hand-entered IDs are always verified against TMDB.
        candidate = await svc.candidate_from_tmdb_id(tmdb_id, media_type, "https://image.tmdb.org/t/p")
        verified_tmdb_detail = candidate is not None
        if not candidate:
            # A candidate persisted by the server is already tied to a real
            # TMDB search result. Keep compatibility with older sparse rows.
            persisted = existing_message.get("match_candidates") or []
            if isinstance(persisted, str):
                try:
                    persisted = json.loads(persisted)
                except json.JSONDecodeError:
                    persisted = []
            known = next((item for item in persisted if isinstance(item, dict) and int(item.get("tmdb_id") or 0) == tmdb_id and item.get("media_type") in {None, media_type}), None)
            if known is not None and existing_message.get("match_status") == "needs_confirmation":
                candidate = {**known, "tmdb_id":tmdb_id, "media_type":media_type,
                             "title":str(known.get("title") or body.get("title") or existing_message.get("title") or ""),
                             "year":str(known.get("year") or body.get("year") or ""),
                             "poster_url":str(known.get("poster_url") or body.get("poster_url") or ""),
                             "rating":known.get("rating", body.get("rating"))}
            else:
                raise HTTPException(status_code=404, detail="TMDB 查不到这个编号,检查类型和编号")
        title = str(candidate["title"])
        matched = {"title": title, "matched_title": title, "tmdb_id": tmdb_id, "media_type": media_type, "year": str(candidate.get("year") or ""), "poster_url": str(candidate.get("poster_url") or ""), "rating": candidate.get("rating")}
        state.setdefault("matches", {})[key] = matched
        row = await asyncio.to_thread(svc.CHANNEL_DB.get_message, channel_id, int(message_id))
        if row:
            canonical_name = svc.clean_channel_title(str(row.get("title") or ""))
            await asyncio.to_thread(svc.CHANNEL_DB.save_title_tmdb_mapping, canonical_name, matched)
            await asyncio.to_thread(svc.CHANNEL_DB.apply_manual_match, channel_id, int(message_id), matched)
            await asyncio.to_thread(svc.CHANNEL_DB.save_tmdb_name_cache, media_type, tmdb_id, title, str(candidate.get("year") or ""))
    await asyncio.to_thread(svc.write_phase1_state, state)
    if action == "rematch" and verified_tmdb_detail and svc.auto_transfer_enabled(state):
        bound_row = await asyncio.to_thread(svc.CHANNEL_DB.get_message, channel_id, int(message_id))
        if bound_row and str(bound_row.get("link_status") or "") == "ok":
            queued = await svc.auto_transfer_channel_rows([bound_row])
            if queued:
                return {"ok": True, "action": action, "queued": True, "status": "queued", "message": "已加入转存队列，正在解析分享，稍后在任务页看进度"}
    return {"ok": True, "action": action}


@router.get("/api/media-resources/{media_id}")
async def media_resources(request: Request, media_id: int, title: str = "", media_type: str = "", svc=Depends(get_services)):
    svc.require_auth(request)
    channels_data = await svc.get_channels_data()
    rows = await asyncio.to_thread(svc.CHANNEL_DB.resources_for_tmdb, media_id)
    if not rows:
        search_title = str(title or "").strip()
        lookup_types = [media_type] if media_type in {"movie", "tv"} else ["tv", "movie"]
        if not search_title:
            for lookup_type in lookup_types:
                try:
                    detail, _ = await svc.tmdb_request(f"{lookup_type}/{media_id}", {"language": "zh-CN"})
                    search_title = str((detail.get("name") if lookup_type == "tv" else detail.get("title")) or "").strip()
                    if search_title: break
                except HTTPException:
                    continue
        if search_title:
            fuzzy = await asyncio.to_thread(svc.CHANNEL_DB.search_resource_groups, search_title, None, None, 500, True)
            exact_name = svc.normalize_media_name(search_title)
            rows = [item for group in fuzzy for item in group["items"] if svc.normalize_media_name(item.get("matched_title") or item.get("title") or "") == exact_name or svc.normalize_media_name(item.get("title") or "") == exact_name]
    phase_state = await asyncio.to_thread(svc.read_phase1_state)
    overrides = phase_state.get("matches", {})
    ignored = set(str(x) for x in phase_state.get("ignored", []))
    quark_rows = [m for m in rows if m.get("link_type") == "quark"]
    validity = {}
    uncached = []
    for message in quark_rows:
        valid = svc.peek_quark_link(str(message.get("link") or ""))
        validity[f"{message.get('channel_id')}:{message.get('message_id')}"] = valid
        if valid is None:
            uncached.append(message)
        elif valid is False:
            await asyncio.to_thread(svc.CHANNEL_DB.mark_link_invalid, str(message.get("channel_id")), int(message.get("message_id")))
    if uncached:
        by_link = {str(m.get("link") or ""): m for m in uncached}
        def _mark_dead(url: str) -> None:
            message = by_link.get(url)
            if message:
                svc.CHANNEL_DB.mark_link_invalid(str(message.get("channel_id")), int(message.get("message_id")))
        asyncio.create_task(svc.validate_quark_links_background(
            [(str(m.get("link") or ""), str(m.get("extract_code") or "")) for m in uncached], _mark_dead))
    resources = []
    for message in rows:
        if validity.get(f"{message.get('channel_id')}:{message.get('message_id')}") is False:
            continue
        key = f"{message.get('channel_id')}:{message.get('message_id')}"
        if key in ignored:
            continue
        provider = "夸克" if message.get("link_type") == "quark" else svc.supported_share_url(message.get("link") or "")
        if not provider:
            continue
        resource = {**message, **(overrides.get(key) or {})}
        channel = channels_data.get(str(message.get("channel_id"))) or {}
        resources.append({**resource, "channel_title": channel.get("title") or resource.get("channel_title") or message.get("channel_id"), "publisher": channel.get("username") or channel.get("title") or message.get("channel_id"), "clouds": [provider], "provider": provider, "price_label": "未标注", "unlocked_count": None, "episode_range": "未识别", "size": message.get("size")})
    return {"items": resources}


