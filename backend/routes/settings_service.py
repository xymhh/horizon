"""settings_service 路由（独立版适配器，只做翻译，业务在 core/app）。"""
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


@router.get("/api/settings")
async def settings(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    current = await svc.get_settings_data()
    public = {key: value for key, value in current.items() if key not in svc.SENSITIVE_KEYS and key not in svc.LEGACY_SETTING_KEYS}
    phase_state = await asyncio.to_thread(svc.read_phase1_state)
    public["unlock_budget"] = int(phase_state.get("preferences", {}).get("unlock_budget", 0) or 0)
    public["auto_transfer_enabled"] = svc.auto_transfer_enabled(phase_state)
    public["ai_api_key_configured"] = bool(str((phase_state.get("settings") or {}).get("ai_api_key") or "").strip())
    public["ai_api_key"] = ""
    return public


@router.put("/api/settings")
async def update_settings(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="设置内容格式不正确")
    for key in svc.LEGACY_SETTING_KEYS:
        payload.pop(key, None)
    async with svc._SETTINGS_LOCK:
        current = await svc.get_settings_data()
        try:
            svc.channel_ai.validate({**svc.channel_ai.DEFAULTS, **current, **payload})
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        state = await asyncio.to_thread(svc.read_phase1_state)
        app_settings = {
            "unlock_budget": max(0, int(payload.pop("unlock_budget", current.get("unlock_budget", 0)) or 0)),
            "auto_transfer_enabled": bool(payload.pop("auto_transfer_enabled", current.get("auto_transfer_enabled", True))),
        }
        local_payload = {key: value for key, value in payload.items() if key in svc.DEFAULT_SETTINGS and key not in svc.SENSITIVE_KEYS}
        existing_ai_key = str((state.get("settings") or {}).get("ai_api_key") or "")
        submitted_ai_key = str(payload.get("ai_api_key") or "").strip()
        local_payload["ai_api_key"] = submitted_ai_key or existing_ai_key
        state["settings"] = {key: value for key, value in {**current, **local_payload}.items() if key not in svc.LEGACY_SETTING_KEYS}
        state.setdefault("preferences", {}).update(app_settings)
        await asyncio.to_thread(svc.write_phase1_state, state)
        result = {**state["settings"], **app_settings}
        public_result = {key: value for key, value in result.items() if key not in svc.SENSITIVE_KEYS}
        public_result["ai_api_key"] = ""
        public_result["ai_api_key_configured"] = bool(str((state.get("settings") or {}).get("ai_api_key") or "").strip())
        svc.wake_ai_queue()
        return public_result


