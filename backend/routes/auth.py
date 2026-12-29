"""auth 路由（独立版适配器，只做翻译，业务在 core/app）。"""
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


@router.post("/api/login")
async def login(request: Request, svc=Depends(get_services)):
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else "unknown")
    now = time.time()
    fails = [t for t in svc._login_fails.get(ip, []) if now - t < 600]
    svc._login_fails[ip] = fails
    if len(fails) >= 5:
        raise HTTPException(status_code=429, detail="尝试次数过多，10 分钟后再试")
    body = await request.json()
    username = str(body.get("username", ""))
    credential = str(body.get("password") or body.get("credential", ""))
    if not svc.verify_admin(username, credential):
        fails.append(now)
        raise HTTPException(status_code=401, detail="用户名或密码不正确")
    svc._login_fails.pop(ip, None)
    request.session.clear()
    request.session["authenticated"] = True
    return {"ok": True}


@router.post("/api/logout")
async def logout(request: Request, svc=Depends(get_services)):
    request.session.clear()
    return {"ok": True}


@router.get("/api/admin-auth")
async def admin_auth_status(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    return {"username": svc.load_admin_auth()["username"]}


@router.put("/api/admin-auth")
async def update_admin_auth(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    auth = svc.load_admin_auth()
    if not svc.verify_admin(auth["username"], str(body.get("current_password", "")), auth):
        raise HTTPException(status_code=401, detail="当前密码不正确")
    username = str(body.get("username", "")).strip()
    if not username:
        raise HTTPException(status_code=422, detail="用户名不能为空")
    new_password = str(body.get("new_password", ""))
    if new_password and len(new_password) < 6:
        raise HTTPException(status_code=422, detail="新密码至少 6 位")
    if new_password:
        salt = secrets.token_hex(16)
        auth = {"username": username, "salt": salt, "password_hash": svc._hash_password(new_password, salt)}
    else:
        auth = {**auth, "username": username}
    svc.save_admin_auth(auth)
    return {"username": username}


@router.post("/api/115/qrcode/start")
async def qrcode_115_start(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    async with svc.httpx.AsyncClient(timeout=20, headers={"User-Agent": "Mozilla/5.0"}) as client:
        resp = await client.get("https://qrcodeapi.115.com/api/1.0/web/1.0/token/")
        data = (resp.json() or {}).get("data") or {}
        if not data.get("uid"):
            raise HTTPException(status_code=502, detail="115 二维码获取失败")
        img = await client.get("https://qrcodeapi.115.com/api/1.0/mac/1.0/qrcode", params={"uid": data["uid"]})
    import base64
    return {"uid": data["uid"], "time": data.get("time"), "sign": data.get("sign"),
            "image": "data:image/png;base64," + base64.b64encode(img.content).decode()}


@router.get("/api/115/qrcode/status")
async def qrcode_115_status(request: Request, uid: str, time: str, sign: str, svc=Depends(get_services)):
    svc.require_auth(request)
    async with svc.httpx.AsyncClient(timeout=20, headers={"User-Agent": "Mozilla/5.0"}) as client:
        resp = await client.get("https://qrcodeapi.115.com/get/status/", params={"uid": uid, "time": time, "sign": sign})
        payload = resp.json() or {}
        status = (payload.get("data") or {}).get("status")
        if status != 2:
            return {"status": status, "logged": False}
        login = await client.post("https://passportapi.115.com/app/1.0/web/1.0/login/qrcode/",
                                  data={"account": uid, "app": "web"})
        result = (login.json() or {}).get("data") or {}
    cookie = result.get("cookie") or {}
    if isinstance(cookie, dict):
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookie.items() if v)
    else:
        cookie_str = str(cookie)
    if not cookie_str:
        raise HTTPException(status_code=502, detail="115 扫码登录未拿到 Cookie")
    await asyncio.to_thread(svc.update_horizon_env, {"ENV_115_COOKIES": cookie_str})
    return {"status": 2, "logged": True, "username": result.get("user_name") or ""}


@router.put("/api/115/cookie")
async def save_115_cookie(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    if svc.load_ttd_connection().get("connected"):
        raise HTTPException(status_code=409, detail="已连接 TTD，115 Cookie 由 TTD 自动同步，断开后可改")
    body = await request.json()
    cookie = str(body.get("cookie") or "").strip()
    pairs = dict(part.split("=", 1) for part in cookie.split(";") if "=" in part)
    pairs = {k.strip().upper(): v.strip() for k, v in pairs.items()}
    if not pairs.get("UID") or not (pairs.get("CID") or pairs.get("SEID")):
        raise HTTPException(status_code=422, detail="Cookie 不完整：要有 UID 和 CID/SEID")
    await asyncio.to_thread(svc.update_horizon_env, {"ENV_115_COOKIES": cookie})
    return {"ok": True, "configured": True}


@router.delete("/api/115/cookie")
async def clear_115_cookie(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    await asyncio.to_thread(svc.update_horizon_env, {"ENV_115_COOKIES": ""})
    return {"ok": True, "configured": False}


@router.delete("/api/tg/login")
async def tg_logout(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    for name in ("tg_session.session", "tg_login_pending.session"):
        f = svc.CONFIG_DIR / name
        if f.exists():
            f.unlink()
    return {"ok": True}


@router.post("/api/tg/login/start")
async def tg_login_start(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    body = await request.json()
    env = await svc.read_horizon_env()
    api_id = str(body.get("api_id") or env.get("ENV_TG_API_ID") or "").strip()
    api_hash = str(body.get("api_hash") or env.get("ENV_TG_API_HASH") or "").strip()
    phone = str(body.get("phone") or "").strip()
    if not api_id.isdigit() or not api_hash or not phone:
        raise HTTPException(status_code=422, detail="填 API ID、API Hash 和手机号（带区号）")
    from telethon import TelegramClient
    session_path = svc.CONFIG_DIR / "tg_login_pending"
    client = TelegramClient(str(session_path), int(api_id), api_hash, proxy=svc.parse_tg_proxy(env), connection_retries=2, timeout=15)
    await client.connect()
    sent = await client.send_code_request(phone)
    svc._tg_pending.clear()
    svc._tg_pending.update({"client": client, "phone": phone, "phone_code_hash": sent.phone_code_hash, "api_id": api_id, "api_hash": api_hash})
    return {"ok": True, "detail": "验证码已发送"}


@router.post("/api/tg/login/verify")
async def tg_login_verify(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    if not svc._tg_pending.get("client"):
        raise HTTPException(status_code=409, detail="先发送验证码")
    body = await request.json()
    client = svc._tg_pending["client"]
    from telethon.errors import SessionPasswordNeededError
    try:
        await client.sign_in(phone=svc._tg_pending["phone"], code=str(body.get("code") or "").strip(),
                             phone_code_hash=svc._tg_pending["phone_code_hash"])
    except SessionPasswordNeededError:
        password = str(body.get("password") or "")
        if not password:
            return {"ok": False, "need_password": True, "detail": "需要两步验证密码"}
        await client.sign_in(password=password)
    me = await client.get_me()
    await client.disconnect()
    pending_file = svc.CONFIG_DIR / "tg_login_pending.session"
    if pending_file.exists():
        pending_file.replace(svc.CONFIG_DIR / "tg_session.session")
    await asyncio.to_thread(svc.update_horizon_env, {"ENV_TG_API_ID": svc._tg_pending["api_id"], "ENV_TG_API_HASH": svc._tg_pending["api_hash"]})
    svc._tg_pending.clear()
    return {"ok": True, "username": getattr(me, "username", "") or getattr(me, "first_name", "") or ""}


@router.get("/api/session")
async def session_status(request: Request, svc=Depends(get_services)):
    return {"authenticated": svc.authenticated(request)}


@router.get("/api/dashboard")
async def dashboard(request: Request, svc=Depends(get_services)):
    return await svc.overview(request)


@router.get("/api/overview")
async def overview(request: Request, svc=Depends(get_services)):
    svc.require_auth(request)
    queues = await svc.get_queues_data()
    channels = await svc.get_channels_data()
    download_items = queues["download"]
    upload_items = queues["upload"]
    download_active = [x for x in download_items if str(x.get("status", "")).lower() in {"downloading", "pending_download"}]
    upload_pending = [x for x in upload_items if str(x.get("status", "")).lower() == "pending_upload"]
    completed = [x for x in download_items if str(x.get("status", "")).lower() == "done"]
    weekly = []
    today = datetime.now().date()
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        count = 0
        for item in completed:
            updated = item.get("completed_at") or item.get("finished_at") or item.get("updated_at")
            try:
                item_day = datetime.fromtimestamp(updated, timezone.utc).date() if isinstance(updated, (int, float)) else datetime.fromisoformat(str(updated).replace("Z", "+00:00")).date()
            except (TypeError, ValueError, OverflowError):
                continue
            count += int(item_day == day)
        weekly.append({"date": day.isoformat(), "label": f"{day.month}/{day.day}", "count": count})
    online_channels = sum(1 for state in channels.values() if str(state.get("status", "")).lower() in {"online", "active", "connected"})
    download_speed = sum(float(x.get("speed") or 0) for x in download_items if x.get("status") == "downloading")
    upload_pending_bytes = sum(int(x.get("size") or 0) for x in upload_pending)
    return {
        "download_speed": download_speed,
        "upload_pending_bytes": upload_pending_bytes,
        "upload_speed_est": svc.upload_speed_estimate(),
        "upload_channel": svc.upload_channel_label(),
        "downloads": len(download_active), "uploads": len(upload_pending),
        "download_completed": len(completed),
        "uploading": sum(1 for x in upload_items if str(x.get("status", "")).lower() == "uploading"),
        "upload_completed": len([x for x in upload_items if str(x.get("status", "")).lower() == "done"]),
        "pending": len(svc.MOCK_PENDING) if svc.MOCK_DATA else 0,
        "channels": len(channels), "online_channels": online_channels,
        "weekly": weekly, "channel_states": channels,
    }


