"""identification 路由（独立版适配器，只做翻译，业务在 core/app）。"""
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


@router.post("/api/settings/ai-test")
async def test_ai_identification(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    answers, _ = await svc.ai_recognizer().dispatch({'probe': ''}, {}, svc.clean_channel_title, probe=True)
    answer = answers['probe']
    if not answer.get('ok'):
        raise HTTPException(status_code=429 if answer.get('deferred') else 400, detail=answer['error'])
    return {"ok": True, "message": "AI 接口连接成功"}


@router.get("/api/channel-identification")
async def channel_identification_status(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    return await asyncio.to_thread(svc.identification_snapshot)


@router.post("/api/channel-identification")
async def channel_identification_submit(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="识别请求内容不正确")
    settings = await svc.get_settings_data()
    if not settings.get("tmdb_auto_match_enabled", True):
        if svc._IDENTIFICATION_ACTIVE or svc._IDENTIFICATION_JOB_LOCK.locked():
            return await asyncio.to_thread(svc.identification_snapshot)
        await svc.backfill_unmatched_channel_messages()
        return await asyncio.to_thread(svc.identification_snapshot)
    channel_id, message_id = str(body.get("channel_id") or ""), body.get("message_id")
    if channel_id or message_id is not None:
        if not channel_id or isinstance(message_id, bool) or not isinstance(message_id, int) or message_id <= 0:
            raise HTTPException(status_code=400, detail="缺少或错误的频道消息标识")
        row = await asyncio.to_thread(svc.CHANNEL_DB.get_message, channel_id, message_id)
        if not row:
            raise HTTPException(status_code=404, detail="找不到对应的频道消息")
        if svc._IDENTIFICATION_ACTIVE or svc._IDENTIFICATION_JOB_LOCK.locked():
            return await asyncio.to_thread(svc.identification_snapshot)
        job_id = f"single-{channel_id}-{message_id}-{time.time_ns()}"
        single_job = {"job_id":job_id,"status":"running","total":1,"completed":0,"queued":0,"running":1,"matched":0,"needs_confirmation":0,"failed":0,"peak_queued":1,"peak_workers":1,"peak_batch":1,"stage":"tmdb","last_error":""}
        async with svc._IDENTIFICATION_JOB_LOCK:
            if svc._IDENTIFICATION_ACTIVE:
                return await asyncio.to_thread(svc.identification_snapshot)
            svc._IDENTIFICATION_ACTIVE = True
            await asyncio.to_thread(svc.CHANNEL_DB.save_identification_job, single_job)
        async def single():
            try:
                env = await svc.read_horizon_env()
                result = await svc.match_channel_message(row, env.get("ENV_TMDB_IMAGE_BASE_URL") or "https://image.tmdb.org/t/p", priority=-1)
                if result and result.get('_ai_ticket'):
                    single_job.update(status='waiting', running=0, stage='AI', ai_count=1)
                    ref = {**row, 'episode': result['evidence']['episode']}
                    await asyncio.to_thread(svc.CHANNEL_DB.enqueue_ai, [([ref], result['_ai_ticket'])], single_job)
                    svc.wake_ai_queue()
                    return
                single_job["completed"] = 1
                single_job["running"] = 0
                single_job["matched"] = int(bool(result and result.get("tmdb_id")))
                single_job["needs_confirmation"] = int(bool(result and result.get("match_status")=="needs_confirmation"))
                single_job["failed"] = int(bool(result and result.get("match_status")=="failed"))
                single_job["status"] = "failed" if single_job["failed"] else "completed"
                single_job["stage"] = "complete" if not single_job["failed"] else "TMDB"
                single_job["last_error"] = (result or {}).get("match_reason") if single_job["failed"] else ""
                await asyncio.to_thread(
                    svc.CHANNEL_DB.update_identification_result, [{"channel_id": channel_id, "message_id": message_id}],
                    result, (result or {}).get("match_reason") or "识别没有结果",
                    (result or {}).get("match_status") or "unmatched", final_job=single_job,
                )
            except Exception as exc:
                single_job.update({"status":"failed","completed":1,"running":0,"failed":1,"stage":"识别","last_error":f"识别失败（{type(exc).__name__}）"})
                await asyncio.to_thread(svc.CHANNEL_DB.save_identification_job, single_job)
            finally:
                svc._IDENTIFICATION_ACTIVE = False
        asyncio.create_task(single())
        return single_job
    prior = await asyncio.to_thread(svc.identification_snapshot)
    if svc._IDENTIFICATION_ACTIVE or prior.get('status') == 'waiting':
        return prior
    task = asyncio.create_task(svc.backfill_unmatched_channel_messages(bool(body.get("retry_failed"))))
    current = prior
    for _ in range(100):
        await asyncio.sleep(0.01)
        current = await asyncio.to_thread(svc.identification_snapshot)
        if task.done() or current.get("status") in {"queued", "running", "paused"}:
            break
    if task.done():
        await task
        current = await asyncio.to_thread(svc.identification_snapshot)
    return current


@router.get("/api/channel-messages")
async def channel_messages(request: Request, channel_id: str = "all", page: int = 1, page_size: int = 20, q: str = "", tab: str = "matched", status: str = "", svc=Depends(get_services)):
    svc.require_auth(request)
    channels_data = await svc.get_channels_data()
    if not channel_id:
        channel_id = "all"
    if channel_id != "all" and channel_id not in channels_data:
        return {"channel_id": channel_id, "tab": tab, "items": [], "total": 0, "page": page, "page_size": page_size, "pages": 0, "sync": {}, "counts": {}, "overview": {}}
    svc.ensure_channel_db_sync(list(channels_data.keys()))
    channel_ids = list(channels_data.keys()) if channel_id == "all" else [channel_id]
    settings = await svc.get_settings_data()
    _, subscriptions = await svc.load_canonical_subscriptions(settings)
    subscribed_ids = {int(e.get("tmdb_id") or 0) for e in subscriptions if int(e.get("tmdb_id") or 0) > 0}
    phase_state = await asyncio.to_thread(svc.read_phase1_state)
    ignored_keys = {str(x) for x in phase_state.get("ignored", [])}
    # 今日按 Asia/Shanghai 切日,消息 date 是 UTC isoformat。
    now_shanghai = datetime.now(timezone(timedelta(hours=8)))
    today_start = now_shanghai.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
    result = await asyncio.to_thread(
        svc.CHANNEL_DB.list_channel_page, channel_ids, tab, page, page_size, q,
        subscribed_ids, ignored_keys, today_start, status,
    )
    syncs = [await asyncio.to_thread(svc.CHANNEL_DB.get_sync, cid) for cid in channel_ids]
    last_check = max((str(s.get("last_sync_at") or "") for s in syncs), default="")
    sync = syncs[0] if len(syncs) == 1 else {
        "stored_count": sum(int(s.get("stored_count") or 0) for s in syncs),
        "backfill_complete": all(s.get("backfill_complete") for s in syncs) if syncs else False,
        "last_sync_at": last_check or None,
        "last_error": next((str(s.get("last_error")) for s in syncs if s.get("last_error")), ""),
    }
    size = max(1, min(page_size, 100))
    total = int(result["total"])
    overview = {
        "monitoring": bool(settings.get("enable_channel_monitor", True)),
        "auto_transfer": svc.auto_transfer_enabled(phase_state),
        "interval_seconds": 300,
        "last_check_at": last_check or None,
        "today": result.get("today") or {},
    }
    if any(item.get('ai_waiting') for item in result['items']):
        reason = (await asyncio.to_thread(svc.ai_usage_snapshot))['paused_reason'] or '正在识别'
        for item in result['items']:
            if item.get('ai_waiting'):
                item['match_reason'] = f'AI 等待重试 · {reason}'
    return {"channel_id": channel_id, "tab": tab, "items": result["items"], "total": total,
            "page": max(1, page), "page_size": size, "pages": (total + size - 1) // size,
            "sync": sync, "counts": result.get("counts") or {}, "overview": overview}


@router.post("/api/channel-monitor/check")
async def channel_monitor_check(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    if svc._CHANNEL_CHECK_TASK is not None and not svc._CHANNEL_CHECK_TASK.done():
        return {"ok": True, "status": "running", "message": "正在检查频道"}
    svc._CHANNEL_CHECK_TASK = asyncio.create_task(svc._channel_immediate_check())
    return {"ok": True, "status": "started", "message": "已开始检查频道"}


@router.get("/rss.xml")
async def rss_feed(channel: str = "", type: str = "quark", limit: int = 100, svc=Depends(get_services)):
    import xml.etree.ElementTree as ET
    link_type = "quark" if type == "quark" else None
    settings = await svc.get_settings_data()
    active_channels = svc.parse_channel_list(settings.get("monitor_channels"))
    if channel and channel not in active_channels:
        rows = []
    else:
        selected_channels = [channel] if channel else active_channels
        rows = []
        for selected in selected_channels:
            rows.extend(await asyncio.to_thread(svc.CHANNEL_DB.list_recent, selected, limit, link_type))
        rows.sort(key=lambda row: str(row.get("date") or row.get("created_at") or ""), reverse=True)
        rows = rows[:max(1, min(limit, 500))]
    rss = ET.Element("rss", {"version": "2.0"}); feed = ET.SubElement(rss, "channel")
    ET.SubElement(feed, "title").text = "视界 Horizon 频道消息"
    ET.SubElement(feed, "link").text = "https://horizon.xymhh.eu.org/"
    ET.SubElement(feed, "description").text = "视界 Horizon 已匹配频道消息"
    for row in rows:
        item = ET.SubElement(feed, "item")
        ET.SubElement(item, "title").text = str(row.get("matched_title") or row.get("title") or "频道消息")
        ET.SubElement(item, "description").text = str(row.get("text") or "")
        ET.SubElement(item, "link").text = str(row.get("link") or "")
        ET.SubElement(item, "guid").text = f"{row.get('channel_id')}:{row.get('message_id')}"
        ET.SubElement(item, "pubDate").text = str(row.get("date") or row.get("created_at") or "")
        ET.SubElement(item, "category").text = str(row.get("channel_id") or "")
    from fastapi.responses import Response
    return Response(ET.tostring(rss, encoding="utf-8", xml_declaration=True), media_type="application/rss+xml; charset=utf-8")


