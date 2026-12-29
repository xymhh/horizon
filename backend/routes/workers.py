"""workers 路由（独立版适配器，只做翻译，业务在 core/app）。"""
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


@router.get("/api/media-tasks")
async def media_tasks(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    rows = await asyncio.to_thread(svc.CHANNEL_DB.list_media_tasks, 500)
    return {"items": [{**{key: value for key, value in row.items() if key != "gopeed_req"}, "id": row["task_id"], "task_time": row["created_at"], "_kind": "upload" if row.get("status") in {"pending_upload", "uploading"} else "download", "_source": "视界", "total_size": row.get("size"), "name": row.get("planned_name") or row.get("title"), "series_name": row.get("title")} for row in rows]}


@router.post("/api/media-tasks")
async def create_manual_media_task(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="任务参数格式不正确")
    task = await svc.create_media_transfer_task(
        source_url=str(body.get("url") or ""), title=str(body.get("title") or ""),
        tmdb_id=int(body.get("tmdb_id") or 0), media_type=str(body.get("media_type") or ""),
        year=str(body.get("year") or ""), season=int(body.get("season") or 0), episode=int(body.get("episode") or 0),
        channel_id=str(body.get("channel_id") or ""), message_id=int(body.get("message_id") or 0) or None,
        source=str(body.get("source") or "manual"), share_pw=str(body.get("share_pw") or ""),
    )
    return {"ok": True, "task": task}


