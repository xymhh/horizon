"""task_center 路由（独立版适配器，只做翻译，业务在 core/app）。"""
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


@router.get("/api/tasks")
async def task_center(request: Request, group: str = "download", page: int = 1, page_size: int = 10, svc=Depends(get_services)):
    svc.require_auth(request)
    if group not in {"download", "upload", "failed"}:
        raise HTTPException(status_code=400, detail="任务组只能是 download、upload 或 failed")
    page_size = min(10, max(1, int(page_size or 10)))
    page = max(1, int(page or 1))
    active_items = await svc.get_task_center_items()
    counts = {name: sum(1 for item in active_items if item.get("_task_group") == name) for name in ("download", "upload", "failed")}
    all_items = [item for item in active_items if item.get("_task_group") == group]
    total = len(all_items)
    # 分页按"展示单元"算:进行中每集一行,排队按剧整组折叠成一行(设计稿),
    # 不能先按集分页再折叠,否则 90 集排队会被切成 9 页、每页只折 10 集。
    running_statuses = {"downloading", "uploading", "pause", "paused", "failed"}
    running = [item for item in all_items if str(item.get("status")) in running_statuses]
    queued = [item for item in all_items if str(item.get("status")) not in running_statuses]
    queued_groups: dict[str, list[dict[str, Any]]] = {}
    for item in queued:
        key = str(item.get("tmdb_id") or item.get("title") or item.get("planned_name") or "")
        queued_groups.setdefault(key, []).append(item)
    units: list[dict[str, Any]] = [{"_unit": "row", "item": item} for item in running]
    for key, items in queued_groups.items():
        if len(items) == 1:
            units.append({"_unit": "row", "item": items[0]})
        else:
            units.append({"_unit": "group", "key": key, "items": items})
    pages = (len(units) + page_size - 1) // page_size if units else 0
    page = min(page, pages or 1)
    visible_units = units[(page - 1) * page_size:page * page_size]
    metadata_cache: dict[tuple[int, str], dict[str, Any]] = {}
    missing_cache: dict[tuple[int, str], int | None] = {}

    async def enrich(raw: dict[str, Any]) -> dict[str, Any]:
        item = dict(raw)
        try:
            tmdb_id = int(item.get("tmdb_id") or 0)
        except (TypeError, ValueError):
            tmdb_id = 0
        media_type = str(item.get("media_type") or ("tv" if item.get("season") or item.get("episode") else "movie"))
        cache_key = (tmdb_id, media_type)
        if tmdb_id > 0 and cache_key not in metadata_cache:
            try:
                metadata_cache[cache_key] = await svc.get_task_center_media_metadata(item)
            except (HTTPException, TypeError, ValueError):
                metadata_cache[cache_key] = {}
        metadata = metadata_cache.get(cache_key, {})
        item["title"] = metadata.get("title") or item.get("title") or item.get("series_name") or item.get("planned_name") or item.get("name") or "未命名任务"
        item["year"] = metadata.get("year") or item.get("year") or ""
        item["poster_url"] = metadata.get("poster_url") or item.get("poster_url") or ""
        item["media_type"] = metadata.get("media_type") or media_type
        if item["media_type"] == "tv" and tmdb_id > 0 and cache_key not in missing_cache:
            try:
                missing = await svc.get_emby_missing_data("tv", tmdb_id)
                missing_cache[cache_key] = int(missing.get("count") or 0) if missing.get("configured") and not missing.get("error") else None
            except (HTTPException, TypeError, ValueError):
                missing_cache[cache_key] = None
        missing_count = missing_cache.get(cache_key)
        if missing_count is not None:
            item["missing_count"] = missing_count
        item.update(svc.task_wait_info(item))
        item.pop("_task_group", None)
        return item

    compact_fields = ("id", "task_id", "gopeed_task_id", "title", "season", "episode", "size", "total_size", "status", "stage", "source", "created_at", "_source", "error")
    result: list[dict[str, Any]] = []
    for unit in visible_units:
        if unit["_unit"] == "row":
            row = await enrich(unit["item"])
            row["_queued"] = str(row.get("status")) not in running_statuses
            result.append(row)
            continue
        items = sorted(unit["items"], key=lambda x: (int(x.get("season") or 0), int(x.get("episode") or 0)))
        head = await enrich(items[0])
        episodes = [int(x.get("episode") or 0) for x in items if int(x.get("episode") or 0)]
        result.append({
            "_unit": "group", "key": unit["key"], "id": f"group:{unit['key']}",
            "title": head["title"], "year": head.get("year") or "", "poster_url": head.get("poster_url") or "",
            "tmdb_id": head.get("tmdb_id"), "media_type": head.get("media_type"),
            "status": items[0].get("status"), **svc.task_wait_info(items[0]),
            "count": len(items),
            "episode_min": min(episodes) if episodes else None,
            "episode_max": max(episodes) if episodes else None,
            "total_size": sum(int(x.get("total_size") or x.get("size") or 0) for x in items),
            "items": [{**{field: x.get(field) for field in compact_fields},
                       **svc.task_wait_info(x)} for x in items],
        })
    summary = {
        "download_speed": sum(int(x.get("speed") or 0) for x in active_items if str(x.get("status")) == "downloading"),
        # CD2's own globalBytesPerSecond is the real upload speed; per-task
        # speeds are derived from transferredBytes deltas and only sum to
        # roughly this. Fall back to the sum if CD2 reported no global.
        "upload_speed": int(svc.cd2_client.last_global_speed()) or sum(int(x.get("speed") or 0) for x in active_items if str(x.get("status")) == "uploading"),
        "downloading": sum(1 for x in active_items if str(x.get("status")) == "downloading"),
        "uploading": sum(1 for x in active_items if str(x.get("status")) == "uploading"),
    }
    try:
        usage = shutil.disk_usage(svc.DOWNLOADS_DIR)
        summary["disk_free"] = usage.free
        summary["disk_total"] = usage.total
    except OSError:
        pass
    return {"group": group, "page": page, "page_size": page_size, "total": total, "units_total": len(units), "pages": pages, "counts": counts, "summary": summary, "items": result}


@router.post("/api/task-actions")
async def task_actions(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="任务操作格式不正确")
    action = str(body.get("action") or "")
    ids = list(dict.fromkeys(str(value).strip() for value in body.get("ids", []) if str(value).strip())) if isinstance(body.get("ids"), list) else []
    if action in {"delete", "clear_failed"} and body.get("confirmed") is not True:
        raise HTTPException(status_code=400, detail="删除操作需要确认")
    tasks = await svc._task_action_gopeed_map()
    local_rows = await asyncio.to_thread(svc.CHANNEL_DB.list_media_tasks, 2000)
    local_by_id = {str(row.get("task_id")): row for row in local_rows}
    local_by_gopeed = {str(row.get("gopeed_task_id")): row for row in local_rows if row.get("gopeed_task_id")}
    if action in {"pause_all", "continue_all"}:
        verb = "pause" if action == "pause_all" else "continue"
        statuses = {"running", "ready", "wait"} if action == "pause_all" else {"pause"}
        selected = [task_id for task_id, task in tasks.items() if str(task.get("status") or "").casefold() in statuses]
        failures = []
        for task_id in selected:
            try:
                await svc.gopeed_request("PUT", f"/api/v1/tasks/{urllib.parse.quote(task_id, safe='')}/{verb}", timeout=15)
            except HTTPException as exc:
                failures.append({"id": task_id, "error": exc.detail})
        return {"ok": not failures, "action": action, "affected": len(selected) - len(failures), "failures": failures}
    if action == "clear_failed":
        failed_ids = [task_id for task_id, task in tasks.items() if str(task.get("status") or "").casefold() == "error"]
        failures = []
        affected = 0
        for task_id in failed_ids:
            try:
                await svc._delete_gopeed_task(task_id, tasks[task_id], local_by_gopeed.get(task_id))
                affected += 1
            except (HTTPException, OSError) as exc:
                failures.append({"id": task_id, "error": getattr(exc, "detail", str(exc))})
        rows_with_gopeed = {str(row.get("task_id")) for row in local_by_gopeed.values()}
        for row in local_rows:
            local_id = str(row.get("task_id") or "")
            if row.get("status") != "failed" or local_id in rows_with_gopeed:
                continue
            try:
                await svc._delete_gopeed_task(str(row.get("gopeed_task_id") or ""), None, row)
                affected += 1
            except (HTTPException, OSError) as exc:
                failures.append({"id": local_id, "error": getattr(exc, "detail", str(exc))})
        return {"ok": not failures, "action": action, "affected": affected, "failures": failures}
    if action not in {"pause", "continue", "delete", "retry"}:
        raise HTTPException(status_code=400, detail="不支持的任务操作")
    if not ids or len(ids) > 500:
        raise HTTPException(status_code=400, detail="任务 ID 列表为空或超过 500 条")
    completed: list[str] = []
    failures: list[dict[str, str]] = []
    for requested_id in ids:
        row = local_by_id.get(requested_id) or local_by_gopeed.get(requested_id)
        gopeed_id = str((row or {}).get("gopeed_task_id") or requested_id)
        task = tasks.get(gopeed_id)
        try:
            if action in {"pause", "continue"}:
                if task is None:
                    raise HTTPException(status_code=404, detail="找不到 Gopeed 任务")
                verb = "pause" if action == "pause" else "continue"
                await svc.gopeed_request("PUT", f"/api/v1/tasks/{urllib.parse.quote(gopeed_id, safe='')}/{verb}", timeout=15)
                if row:
                    await asyncio.to_thread(svc.CHANNEL_DB.update_media_task, str(row["task_id"]), status="downloading" if action == "continue" else "paused", error="")
            elif action == "delete":
                if row and str(row.get("stage") or "") == "cd2_copy":
                    states = await svc.get_115_upload_states()
                    if states.get(str(row.get("planned_name") or "")) == "uploading":
                        raise HTTPException(status_code=409, detail="115 仍在上传该文件，暂不能删除")
                await svc._delete_gopeed_task(gopeed_id, task, row)
            elif row and str(row.get("stage") or "") in {"upload", "cd2_copy", "upload_recovery"}:
                path = svc.safe_gopeed_local_file({}, row)
                if not path:
                    raise HTTPException(status_code=409, detail="找不到可重试的本地上传文件")
                # A retry requests reconciliation first. The worker must confirm
                # CD2 is readable and has no active upload before preserving a target.
                await asyncio.to_thread(svc.CHANNEL_DB.update_media_task, str(row["task_id"]), status="pending_upload", stage="upload_recovery", error="已请求上传恢复，等待后台核查 CD2 与 115")
            elif task is not None:
                await svc.gopeed_request("PUT", f"/api/v1/tasks/{urllib.parse.quote(gopeed_id, safe='')}/continue", timeout=15)
                if row:
                    await asyncio.to_thread(svc.CHANNEL_DB.update_media_task, str(row["task_id"]), status="downloading", stage="download", error="")
            elif row and row.get("stage") == "submit" and row.get("status") == "pending_reconciliation":
                raise HTTPException(status_code=409, detail="Gopeed 提交结果待对账，未重建任务")
            elif row and str(row.get("gopeed_req") or ""):
                await asyncio.to_thread(svc.reset_media_task_for_redownload, str(row["task_id"]))
                await svc.start_pending_episode_downloads()
            else:
                raise HTTPException(status_code=404, detail="找不到可重试的任务或源文件")
            completed.append(requested_id)
        except (HTTPException, OSError) as exc:
            failures.append({"id": requested_id, "error": getattr(exc, "detail", str(exc))})
    return {"ok": not failures, "action": action, "affected": len(completed), "failures": failures}


@router.get("/api/queues")
async def queues(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    return await svc.get_queues_data()


@router.get("/api/pending")
async def pending(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    return list(svc.MOCK_PENDING) if svc.MOCK_DATA else []


@router.get("/api/channels")
async def channels(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    return await svc.get_channels_data()


