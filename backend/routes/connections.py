"""connections 路由（独立版适配器，只做翻译，业务在 core/app）。"""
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


@router.get("/api/connections")
async def get_connections(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    try:
        env = await svc.read_horizon_env()
    except HTTPException:
        env = {}
    return svc.connections_public(env)


@router.put("/api/connections")
async def update_connections(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="连接设置格式不正确")
    if svc.load_ttd_connection().get("connected"):
        # 已连接 TTD 时同步字段锁定：与当前值不同的修改直接拒绝，断开后可改。
        current = svc.connections_public(await svc.read_horizon_env())
        for field in ("emby_host", "emby_user_id", "tmdb_api_base_url", "tmdb_image_base_url"):
            if field in body and str(body.get(field) or "").strip().rstrip("/") != str(current.get(field) or "").strip().rstrip("/"):
                raise HTTPException(status_code=409, detail="已连接 TTD，该项由 TTD 自动同步，断开后可改")
        if str(body.get("emby_api_key") or "").strip() or str(body.get("tmdb_api_key") or "").strip():
            raise HTTPException(status_code=409, detail="已连接 TTD，密钥由 TTD 自动同步，断开后可改")
    updates: dict[str, str] = {}
    for field, env_key in (("emby_host", "EMBY_HOST"), ("emby_user_id", "ENV_EMBY_USER_ID"),
                           ("tmdb_api_base_url", "ENV_TMDB_API_BASE_URL"),
                           ("tmdb_image_base_url", "ENV_TMDB_IMAGE_BASE_URL"),
                           ("tmdb_language", "ENV_TMDB_LANGUAGE"), ("tmdb_region", "ENV_TMDB_REGION")):
        if field in body:
            value = str(body.get(field) or "").strip().rstrip("/") if "url" in field or field == "emby_host" else str(body.get(field) or "").strip()
            if value and ("url" in field or field == "emby_host") and not value.startswith(("http://", "https://")):
                raise HTTPException(status_code=422, detail="地址要以 http:// 或 https:// 开头")
            updates[env_key] = value
    # 密钥留空 = 不修改（从 TTD 复制过来的值不会被空表单冲掉）
    if str(body.get("emby_api_key") or "").strip():
        updates["EMBY_API_KEY"] = str(body["emby_api_key"]).strip()
    if str(body.get("tmdb_api_key") or "").strip():
        updates["ENV_TMDB_API_KEY"] = str(body["tmdb_api_key"]).strip()
    if updates:
        await asyncio.to_thread(svc.update_horizon_env, updates)
    return svc.connections_public(await svc.read_horizon_env())


@router.post("/api/connections/test")
async def test_connection(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    target = str(body.get("target") or "")
    env = await svc.read_horizon_env()
    try:
        async with svc.httpx.AsyncClient(timeout=15) as client:
            if target == "emby":
                base, saved_key, _ = svc.emby_settings_from_env(env)
                base = str(body.get("emby_host") or base).strip().rstrip("/")
                key = str(body.get("emby_api_key") or saved_key).strip()
                if not base or not key:
                    raise HTTPException(status_code=422, detail="先填 Emby 地址和 API Key")
                resp = await client.get(f"{base}/System/Info", params={"api_key": key})
            elif target == "tmdb":
                base = str(body.get("tmdb_api_base_url") or env.get("ENV_TMDB_API_BASE_URL") or "https://api.themoviedb.org/3").strip().rstrip("/")
                key = str(body.get("tmdb_api_key") or env.get("ENV_TMDB_API_KEY") or "").strip()
                if not key:
                    raise HTTPException(status_code=422, detail="先填 TMDB API Key")
                resp = await client.get(f"{base}/configuration", params={"api_key": key})
            else:
                raise HTTPException(status_code=422, detail="不知道测哪个连接")
    except svc.httpx.HTTPError:
        raise HTTPException(status_code=502, detail="连接失败，检查地址和网络") from None
    if resp.status_code >= 400:
        raise HTTPException(status_code=422, detail=f"连接失败（HTTP {resp.status_code}），检查地址和密钥")
    return {"ok": True, "connected": True}


@router.get("/api/ttd")
async def ttd_status(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    return svc.ttd_public(svc.load_ttd_connection())


@router.post("/api/ttd/connect")
async def ttd_connect(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    conn = {"base_url": str(body.get("base_url") or "").strip(),
            "username": str(body.get("username") or "").strip(),
            "password": str(body.get("password") or "")}
    if not conn["password"]:
        saved = svc.load_ttd_connection()
        if saved.get("username") == conn["username"] and saved.get("base_url") == conn["base_url"].rstrip("/"):
            conn["password"] = str(saved.get("password") or "")
    return await svc.ttd_fetch_and_sync(conn)


@router.post("/api/ttd/sync")
async def ttd_resync(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    conn = svc.load_ttd_connection()
    if not conn.get("connected"):
        raise HTTPException(status_code=409, detail="还没连接 TTD")
    return await svc.ttd_fetch_and_sync(conn)


@router.delete("/api/ttd")
async def ttd_disconnect(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    # 断开只删连接信息，已同步到视界的配置保留，字段恢复可改。
    try:
        svc.TTD_CONNECTION_FILE.unlink()
    except OSError:
        pass
    return svc.ttd_public({})


@router.get("/api/cd2/token")
async def cd2_token_status(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    configured = bool(await asyncio.to_thread(svc.cd2_client.read_token, svc.CD2_TOKEN_FILE))
    state = svc._read_cd2_test_state() if configured else {}
    return {"configured": configured, "connected": bool(state.get("connected")), "tested_at": state.get("tested_at") or ""}


@router.put("/api/cd2/token")
async def save_cd2_token(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    payload = await request.json()
    token = str(payload.get("token", "")).strip() if isinstance(payload, dict) else ""
    if not token:
        return {"configured": bool(await asyncio.to_thread(svc.cd2_client.read_token, svc.CD2_TOKEN_FILE))}
    await asyncio.to_thread(svc.cd2_client.store_token, svc.CD2_TOKEN_FILE, token)
    svc._cd2_test_state_file().unlink(missing_ok=True)
    return {"configured": True, "connected": False}


@router.delete("/api/cd2/token")
async def delete_cd2_token(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    await asyncio.to_thread(svc.cd2_client.clear_token, svc.CD2_TOKEN_FILE)
    svc._cd2_test_state_file().unlink(missing_ok=True)
    return {"configured": False, "connected": False}


@router.post("/api/cd2/test")
async def cd2_test(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    token = await asyncio.to_thread(svc.cd2_client.read_token, svc.CD2_TOKEN_FILE)
    if not token:
        raise HTTPException(status_code=422, detail="先填 CD2 令牌并保存")
    try:
        await svc.measured_cd2_uploads(token)
    except svc.grpc.RpcError as exc:
        status, reason = svc.cd2_client.grpc_error_reason(exc)
        raise HTTPException(status_code=status, detail=reason) from None
    except (OSError, ValueError):
        raise HTTPException(status_code=502, detail="CD2 连接失败") from None
    tested_at = datetime.now(timezone.utc).isoformat()
    try:
        svc._cd2_test_state_file().parent.mkdir(parents=True, exist_ok=True)
        svc._cd2_test_state_file().write_text(json.dumps({"connected": True, "tested_at": tested_at}), encoding="utf-8")
    except OSError:
        pass
    return {"ok": True, "connected": True, "tested_at": tested_at}


@router.get("/api/cd2/uploads")
async def cd2_uploads(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    token = await asyncio.to_thread(svc.cd2_client.read_token, svc.CD2_TOKEN_FILE)
    if not token:
        return {"configured": False, "tasks": [], "reason": "CD2 进度令牌未保存，请在设置中填写并保存"}
    try:
        tasks = await svc.measured_cd2_uploads(token)
    except svc.grpc.RpcError as exc:
        status, reason = svc.cd2_client.grpc_error_reason(exc)
        raise HTTPException(status_code=status, detail=reason) from None
    except (OSError, ValueError):
        raise HTTPException(status_code=502, detail="读取 CD2 上传任务失败") from None
    return {"configured": True, "tasks": tasks, "global_speed": svc.cd2_client.last_global_speed()}


