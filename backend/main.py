from __future__ import annotations

import asyncio
import hmac
import hashlib
import glob
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import threading
import unicodedata
import time
import zipfile
import tempfile
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import grpc
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from core.transfer import cd2_client
from core.channel_monitor import ai as channel_ai
from core.channels import sites as site_channels
from core.transfer.quark_check import check_quark_link, peek_quark_link, validate_quark_links_background
from core.channels import hdhaven_login
from core.channels import re0_login
from core.channel_monitor.db import ChannelDatabase
from core.runtime_stats import Operation

# 核心库不直读环境变量，独立版适配器在此注入（默认值与抽取前一致）。
site_channels.RE0_BASE = os.environ.get("RE0_BASE_URL", "https://re0.me").rstrip("/")
hdhaven_login._PROXY = os.environ.get("HDHAVEN_PROXY", "").strip() or None
cd2_client.CD2_GRPC_TARGET = os.getenv("CD2_GRPC_TARGET", "clouddrive2:19798")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("HORIZON_DATA_DIR", "/data"))
CONFIG_DIR = Path(os.getenv("HORIZON_CONFIG_DIR", "/config"))
CREDENTIALS_FILE = CONFIG_DIR / "channel_credentials.json"
GOPEED_BASE_URL = os.getenv("GOPEED_BASE_URL", "http://gopeed:9999").rstrip("/")
GOPEED_TOKEN = os.getenv("GOPEED_TOKEN", "")
CHANNEL_CACHE_TTL = 300  # TG 频道名/最新消息缓存 5 分钟
CHANNEL_ERROR_CACHE_TTL = 60
MOCK_DATA = os.getenv("MOCK_DATA", "false").lower() in {"1", "true", "yes", "on"}
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "") or "admin"
ADMIN_AUTH_FILE = CONFIG_DIR / "admin_auth.json"
SESSION_SECRET = os.getenv("SESSION_SECRET") or secrets.token_urlsafe(32)
CD2_TOKEN_FILE = Path(os.getenv("CD2_TOKEN_FILE", "/secrets/cd2_api_token"))
GOPEED_DOWNLOAD_PATH = "/app/Downloads"
DOWNLOADS_DIR = Path(os.getenv("DOWNLOADS_DIR", GOPEED_DOWNLOAD_PATH))
CD2_DOWNLOADS_PATH = os.getenv("CD2_DOWNLOADS_PATH", "/mnt/media/downloads").rstrip("/")
PHASE1_STATE_FILE = Path(os.getenv("PHASE1_STATE_FILE", "/secrets/phase1_state.json"))
CHANNEL_DB_FILE = Path(os.getenv("CHANNEL_DB_FILE", "/secrets/channel_messages.db"))
CHANNEL_DB = ChannelDatabase(CHANNEL_DB_FILE)
APP_REVISION = os.getenv("HORIZON_GIT_SHA", "unknown")
WORKERS = {key: Operation() for key in ("media", "download_scheduler", "channels", "ttd")}
DEPENDENCIES = {key: Operation() for key in ("gopeed_tasks", "cd2_uploads", "115_uploads")}

DEFAULT_SETTINGS: dict[str, Any] = {
    "enable_channel_monitor": True,
    "monitor_channels": "",
    "max_downloads": 5,
    "max_uploads": 2,
    "disk_reserve_gb": 20,
    "cd2_upload_dir": "/CloudNAS/TTD/频道",
    "ai_identification_enabled": False,
    "ai_api_base_url": "",
    "ai_api_key": "",
    "ai_model": "",
    **channel_ai.DEFAULTS,
    "tmdb_auto_match_enabled": True,
}

# 已删除的黑白名单关键字设置，读到旧状态时直接丢弃。
LEGACY_SETTING_KEYS = {"subscription_whitelist", "subscription_blacklist", "use_ttd_whitelist", "use_ttd_subscriptions", "proxy_url", "dry_run", "unlock_budget"}

MOCK_SETTINGS: dict[str, Any] = dict(DEFAULT_SETTINGS)

MOCK_QUEUES = [
    {"title": "凡人修仙传", "year": 2023, "season": 3, "episode": 126, "tmdb_id": 210714, "planned_name": "凡人修仙传 年番 第126集", "size": 2147483648, "status": "downloading", "gopeed_task_id": "mock-task-1"},
    {"title": "凡人修仙传", "year": 2023, "season": 3, "episode": 125, "tmdb_id": 210714, "planned_name": "凡人修仙传 年番 第125集", "size": 2013265920, "status": "done"},
    {"title": "灵笼", "year": 2019, "season": 2, "episode": 8, "tmdb_id": 81897, "planned_name": "灵笼 第二季 第8集", "size": 1610612736, "status": "pending_download"},
    {"title": "仙逆", "year": 2023, "season": 1, "episode": 92, "tmdb_id": 220044, "planned_name": "仙逆 第92集", "size": 1879048192, "status": "done"},
    {"title": "牧神记", "year": 2024, "season": 1, "episode": 61, "tmdb_id": 252940, "planned_name": "牧神记 第61集", "size": 2684354560, "status": "downloading", "gopeed_task_id": "mock-task-2"},
    {"title": "斗破苍穹", "year": 2017, "season": 5, "episode": 78, "tmdb_id": 74279, "planned_name": "斗破苍穹 年番 第78集", "size": 1395864371, "status": "failed", "error": "下载连接中断"},
    {"title": "大主宰", "year": 2023, "season": 1, "episode": 45, "tmdb_id": 221476, "planned_name": "大主宰 第45集", "size": 1744830464, "status": "pending_upload"},
    {"title": "星际穿越", "year": 2014, "season": 0, "episode": 0, "tmdb_id": 157336, "planned_name": "星际穿越", "size": 5368709120, "status": "done"},
]
MOCK_GOPEED_TASKS = {
    "mock-task-1": {"downloaded": 1503238553, "speed": 4.2 * 1024 * 1024},
    "mock-task-2": {"downloaded": 805306368, "speed": 2.7 * 1024 * 1024},
}
MOCK_PENDING = [
    {"id": "p1", "name": "凡人修仙传 年番", "episode": 126, "size": 2147483648, "candidate_size": 2415919104, "status": "waiting", "settle_at": (datetime.now(timezone.utc) + timedelta(minutes=18)).isoformat()},
    {"id": "p2", "name": "灵笼 第二季", "episode": 8, "size": 1610612736, "candidate_size": 0, "status": "waiting", "settle_at": (datetime.now(timezone.utc) + timedelta(minutes=42)).isoformat()},
]
def mock_channels() -> dict[str, dict[str, Any]]:
    now = datetime.now(timezone.utc)
    channel_ids = parse_channel_list(str(MOCK_SETTINGS.get("monitor_channels") or "")) or ["mock-channel"]
    samples = [
        ("《凡人修仙传》年番 第126集 4K 更新 https://pan.quark.cn/s/mock1", True),
        ("《仙逆》第92集 已更新", False),
        ("《牧神记》第61集 https://pan.quark.cn/s/mock2", True),
    ]
    messages = []
    for index, (text, has_quark) in enumerate(samples * 17):
        title, link, extract_code = extract_channel_title_and_link(text)
        messages.append({"id": 5284 - index, "date": (now - timedelta(minutes=12 * index + 4)).isoformat(), "text": text, "title": title, "link": link, "extract_code": extract_code, "has_quark": has_quark})
    messages = messages[:50]
    return {
        channel_id: {
            "title": f"示例频道 {index + 1}", "username": f"demo_{index + 1}",
            "messages": messages, "messages_total": len(messages),
            "last_message_id": messages[0]["id"], "checked_at": now.isoformat(), "status": "online",
        }
        for index, channel_id in enumerate(channel_ids)
    }


app = FastAPI(title="夸克频道监控", version="1.0.0")
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, session_cookie="quark_session", same_site="lax", https_only=os.getenv("COOKIE_SECURE", "false").lower() == "true", max_age=60 * 60 * 24 * 14)
app.add_middleware(CORSMiddleware, allow_origins=[], allow_credentials=True, allow_methods=["GET", "POST", "PUT"], allow_headers=["*"])


def authenticated(request: Request) -> bool:
    return bool(request.session.get("authenticated"))


def require_auth(request: Request) -> None:
    if not authenticated(request):
        raise HTTPException(status_code=401, detail="请先登录")


async def read_json_file(name: str, fallback: Any) -> Any:
    if MOCK_DATA:
        return fallback
    path = DATA_DIR / name
    try:
        return json.loads(await asyncio.to_thread(path.read_text, encoding="utf-8"))
    except FileNotFoundError:
        logging.warning("插件数据文件缺失: %s", path)
        return None
    except (json.JSONDecodeError, OSError) as exc:
        logging.warning("无法读取插件数据文件 %s: %s", path, exc)
        return None


def as_items(value: Any, key: str | None = None) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        nested = value.get(key) if key else None
        if isinstance(nested, list):
            return [item for item in nested if isinstance(item, dict)]
        # Some plugin versions persist a map keyed by queue ID.
        return [dict(item, id=item.get("id", item_id)) for item_id, item in value.items() if isinstance(item, dict)]
    return []


def sanitize_response_for_log(value: str, limit: int = 1600) -> str:
    """Keep upstream diagnostics useful while removing common credential values."""
    text = str(value or "")
    for secret in ():
        if secret:
            text = text.replace(secret, "[REDACTED]")
    text = re.sub(
        r'(?i)("?[^"]*(?:access[_-]?token|refresh[_-]?token|token|authorization|cookie|pass|passwd|secret|api[_-]?key)[^"]*"?\s*[:=]\s*)("[^"]*"|[^,\s};&]+)',
        r'\1"[REDACTED]"', text,
    )
    text = re.sub(r"(?i)Bearer\s+[A-Za-z0-9._~+/-]+=*", "Bearer [REDACTED]", text)
    text = re.sub(r"(?i)(cookie:\s*)[^\r\n]+", r"\1[REDACTED]", text)
    text = " ".join(text.split())
    return text[:limit] + ("…" if len(text) > limit else "")



_login_fails: dict[str, list[float]] = {}


def _hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()


def load_admin_auth(path: Path | None = None) -> dict[str, str]:
    path = path or ADMIN_AUTH_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("username") and data.get("salt") and data.get("password_hash"):
            return {k: str(data[k]) for k in ("username", "salt", "password_hash")}
    except (OSError, ValueError):
        pass
    # 首次运行用环境变量里的现有账号播种，避免锁死；之后以本文件为准，与 TTD 无关。
    salt = secrets.token_hex(16)
    auth = {"username": ADMIN_USERNAME, "salt": salt, "password_hash": _hash_password(ADMIN_PASSWORD, salt)}
    save_admin_auth(auth, path)
    return auth


def save_admin_auth(auth: dict[str, str], path: Path | None = None) -> None:
    path = path or ADMIN_AUTH_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(auth, ensure_ascii=False), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path)


def verify_admin(username: str, password: str, auth: dict[str, str] | None = None) -> bool:
    auth = auth or load_admin_auth()
    return bool(password) and hmac.compare_digest(username.strip(), auth["username"]) and hmac.compare_digest(_hash_password(password, auth["salt"]), auth["password_hash"])


@app.post("/api/login")
async def login(request: Request):
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else "unknown")
    now = time.time()
    fails = [t for t in _login_fails.get(ip, []) if now - t < 600]
    _login_fails[ip] = fails
    if len(fails) >= 5:
        raise HTTPException(status_code=429, detail="尝试次数过多，10 分钟后再试")
    body = await request.json()
    username = str(body.get("username", ""))
    credential = str(body.get("password") or body.get("credential", ""))
    if not verify_admin(username, credential):
        fails.append(now)
        raise HTTPException(status_code=401, detail="用户名或密码不正确")
    _login_fails.pop(ip, None)
    request.session.clear()
    request.session["authenticated"] = True
    return {"ok": True}


@app.post("/api/logout")
async def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@app.get("/api/admin-auth")
async def admin_auth_status(request: Request):
    require_auth(request)
    return {"username": load_admin_auth()["username"]}


@app.put("/api/admin-auth")
async def update_admin_auth(request: Request):
    require_auth(request)
    body = await request.json()
    auth = load_admin_auth()
    if not verify_admin(auth["username"], str(body.get("current_password", "")), auth):
        raise HTTPException(status_code=401, detail="当前密码不正确")
    username = str(body.get("username", "")).strip()
    if not username:
        raise HTTPException(status_code=422, detail="用户名不能为空")
    new_password = str(body.get("new_password", ""))
    if new_password and len(new_password) < 6:
        raise HTTPException(status_code=422, detail="新密码至少 6 位")
    if new_password:
        salt = secrets.token_hex(16)
        auth = {"username": username, "salt": salt, "password_hash": _hash_password(new_password, salt)}
    else:
        auth = {**auth, "username": username}
    save_admin_auth(auth)
    return {"username": username}


def update_horizon_env(updates: dict[str, str]) -> None:
    path = CONFIG_DIR / "horizon.env"
    env = parse_user_env(path.read_text(encoding="utf-8")) if path.exists() else {}
    env.update(updates)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(f"{k}={v}\n" for k, v in env.items()), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path)


@app.post("/api/115/qrcode/start")
async def qrcode_115_start(request: Request):
    require_auth(request)
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "Mozilla/5.0"}) as client:
        resp = await client.get("https://qrcodeapi.115.com/api/1.0/web/1.0/token/")
        data = (resp.json() or {}).get("data") or {}
        if not data.get("uid"):
            raise HTTPException(status_code=502, detail="115 二维码获取失败")
        img = await client.get("https://qrcodeapi.115.com/api/1.0/mac/1.0/qrcode", params={"uid": data["uid"]})
    import base64
    return {"uid": data["uid"], "time": data.get("time"), "sign": data.get("sign"),
            "image": "data:image/png;base64," + base64.b64encode(img.content).decode()}


@app.get("/api/115/qrcode/status")
async def qrcode_115_status(request: Request, uid: str, time: str, sign: str):
    require_auth(request)
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "Mozilla/5.0"}) as client:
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
    await asyncio.to_thread(update_horizon_env, {"ENV_115_COOKIES": cookie_str})
    return {"status": 2, "logged": True, "username": result.get("user_name") or ""}


@app.put("/api/115/cookie")
async def save_115_cookie(request: Request):
    require_auth(request)
    if load_ttd_connection().get("connected"):
        raise HTTPException(status_code=409, detail="已连接 TTD，115 Cookie 由 TTD 自动同步，断开后可改")
    body = await request.json()
    cookie = str(body.get("cookie") or "").strip()
    pairs = dict(part.split("=", 1) for part in cookie.split(";") if "=" in part)
    pairs = {k.strip().upper(): v.strip() for k, v in pairs.items()}
    if not pairs.get("UID") or not (pairs.get("CID") or pairs.get("SEID")):
        raise HTTPException(status_code=422, detail="Cookie 不完整：要有 UID 和 CID/SEID")
    await asyncio.to_thread(update_horizon_env, {"ENV_115_COOKIES": cookie})
    return {"ok": True, "configured": True}


@app.delete("/api/115/cookie")
async def clear_115_cookie(request: Request):
    require_auth(request)
    await asyncio.to_thread(update_horizon_env, {"ENV_115_COOKIES": ""})
    return {"ok": True, "configured": False}


@app.delete("/api/tg/login")
async def tg_logout(request: Request):
    require_auth(request)
    for name in ("tg_session.session", "tg_login_pending.session"):
        f = CONFIG_DIR / name
        if f.exists():
            f.unlink()
    return {"ok": True}


_tg_pending: dict[str, Any] = {}


@app.post("/api/tg/login/start")
async def tg_login_start(request: Request):
    require_auth(request)
    body = await request.json()
    env = await read_horizon_env()
    api_id = str(body.get("api_id") or env.get("ENV_TG_API_ID") or "").strip()
    api_hash = str(body.get("api_hash") or env.get("ENV_TG_API_HASH") or "").strip()
    phone = str(body.get("phone") or "").strip()
    if not api_id.isdigit() or not api_hash or not phone:
        raise HTTPException(status_code=422, detail="填 API ID、API Hash 和手机号（带区号）")
    from telethon import TelegramClient
    session_path = CONFIG_DIR / "tg_login_pending"
    client = TelegramClient(str(session_path), int(api_id), api_hash, proxy=parse_tg_proxy(env), connection_retries=2, timeout=15)
    await client.connect()
    sent = await client.send_code_request(phone)
    _tg_pending.clear()
    _tg_pending.update({"client": client, "phone": phone, "phone_code_hash": sent.phone_code_hash, "api_id": api_id, "api_hash": api_hash})
    return {"ok": True, "detail": "验证码已发送"}


@app.post("/api/tg/login/verify")
async def tg_login_verify(request: Request):
    require_auth(request)
    if not _tg_pending.get("client"):
        raise HTTPException(status_code=409, detail="先发送验证码")
    body = await request.json()
    client = _tg_pending["client"]
    from telethon.errors import SessionPasswordNeededError
    try:
        await client.sign_in(phone=_tg_pending["phone"], code=str(body.get("code") or "").strip(),
                             phone_code_hash=_tg_pending["phone_code_hash"])
    except SessionPasswordNeededError:
        password = str(body.get("password") or "")
        if not password:
            return {"ok": False, "need_password": True, "detail": "需要两步验证密码"}
        await client.sign_in(password=password)
    me = await client.get_me()
    await client.disconnect()
    pending_file = CONFIG_DIR / "tg_login_pending.session"
    if pending_file.exists():
        pending_file.replace(CONFIG_DIR / "tg_session.session")
    await asyncio.to_thread(update_horizon_env, {"ENV_TG_API_ID": _tg_pending["api_id"], "ENV_TG_API_HASH": _tg_pending["api_hash"]})
    _tg_pending.clear()
    return {"ok": True, "username": getattr(me, "username", "") or getattr(me, "first_name", "") or ""}


@app.get("/api/session")
async def session_status(request: Request):
    return {"authenticated": authenticated(request)}


@app.get("/api/dashboard")
async def dashboard(request: Request):
    return await overview(request)


@app.get("/api/overview")
async def overview(request: Request):
    require_auth(request)
    queues = await get_queues_data()
    channels = await get_channels_data()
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
        "upload_speed_est": upload_speed_estimate(),
        "upload_channel": upload_channel_label(),
        "downloads": len(download_active), "uploads": len(upload_pending),
        "download_completed": len(completed),
        "uploading": sum(1 for x in upload_items if str(x.get("status", "")).lower() == "uploading"),
        "upload_completed": len([x for x in upload_items if str(x.get("status", "")).lower() == "done"]),
        "pending": len(MOCK_PENDING) if MOCK_DATA else 0,
        "channels": len(channels), "online_channels": online_channels,
        "weekly": weekly, "channel_states": channels,
    }


def queue_status(item: dict[str, Any]) -> str:
    status = str(item.get("status", "")).strip().lower()
    aliases = {"queued": "pending_download", "pending": "pending_download", "waiting": "pending_download", "error": "failed", "completed": "done", "success": "done", "finished": "done"}
    return aliases.get(status, status or "pending_download")


def parse_task_time(value: Any) -> str:
    if value is None or value == "": return ""
    try:
        if isinstance(value, (int, float)):
            number = float(value)
            if number > 10_000_000_000: number /= 1000
            return datetime.fromtimestamp(number, timezone.utc).isoformat()
        text = str(value).strip()
        if text.isdigit():
            return parse_task_time(int(text))
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None: parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError, OSError):
        return ""


GOPEED_SUBMIT_STALE_SECONDS = 600


def gopeed_submit_is_stale(row: dict[str, Any], now: float | None = None) -> bool:
    """A submit parked this long with no Gopeed task is dead, not in flight."""
    stamp = parse_task_time(row.get("updated_at")) or parse_task_time(row.get("created_at"))
    if not stamp:
        return False
    try:
        age = (time.time() if now is None else now) - datetime.fromisoformat(stamp).timestamp()
    except (TypeError, ValueError, OverflowError):
        return False
    return age >= GOPEED_SUBMIT_STALE_SECONDS


def queue_item_time(item: dict[str, Any]) -> str:
    for key in ("created_at", "createdAt", "create_time", "createTime", "added_at", "addedAt", "queued_at", "queuedAt", "started_at", "startedAt", "updated_at", "updatedAt", "finished_at", "finishedAt", "completed_at", "completedAt", "time", "timestamp"):
        parsed = parse_task_time(item.get(key))
        if parsed: return parsed
    return ""


def normalize_queue_item(item: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(item)
    if item.get("_task_type") == "match_confirmation":
        normalized["status"] = "waiting"
    else:
        normalized["status"] = "pending_download" if str(item.get("status") or "").casefold() == "waiting" else queue_status(item)
    normalized["task_time"] = queue_item_time(item) or parse_task_time(item.get("task_time"))
    return normalized


def flatten_gopeed_tasks(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in ("tasks", "data", "list"):
            if isinstance(payload.get(key), list):
                return [x for x in payload[key] if isinstance(x, dict)]
        if isinstance(payload.get("data"), dict):
            return flatten_gopeed_tasks(payload["data"])
    return []


def gopeed_reconciliation_name(task_id: str, planned_name: str) -> str:
    """Download filename in the shared horizon directory.

    The unique [horizon-<task_id>] tag prevents same-name collisions and
    identifies the Gopeed task for reconciliation. It is stripped when the
    file is renamed to its final media name before upload.
    """
    planned = Path(str(planned_name or "download"))
    marker = re.sub(r"[^A-Za-z0-9_-]", "", str(task_id))
    return f"{planned.stem} [horizon-{marker}]{planned.suffix}"


def horizon_download_path() -> str:
    """Gopeed only allows its configured download directory (and category
    dirs) — a horizon subfolder is rejected as "download directory is not
    in white list", which is why manual Gopeed downloads worked while
    Horizon submissions failed. Download into the default directory; the
    unique [horizon-<task_id>] filename tag prevents collisions."""
    return GOPEED_DOWNLOAD_PATH


def gopeed_reconciliation_matches(task: dict[str, Any], task_id: str, planned_name: str = "") -> bool:

    meta = task.get("meta") if isinstance(task.get("meta"), dict) else {}
    opts = meta.get("opts") if isinstance(meta.get("opts"), dict) else {}
    path = str(opts.get("path") or "").replace("\\", "/").rstrip("/")
    name = str(opts.get("name") or "")
    # Current layout: Gopeed default directory, identity is the unique tag
    # in the download filename (planned name kept as a fallback). The old
    # shared horizon subfolder is accepted for tasks submitted before the
    # whitelist fix.
    if path in {horizon_download_path(), str(Path(GOPEED_DOWNLOAD_PATH) / "horizon")}:
        marker = f"[horizon-{re.sub(r'[^A-Za-z0-9_-]', '', str(task_id))}]"
        return marker in name or (bool(planned_name) and name == planned_name)
    # Compatibility for tasks submitted by older Horizon versions, which
    # used one horizon-<task_id> directory per download.
    if path == str(Path(GOPEED_DOWNLOAD_PATH) / f"horizon-{task_id}"):
        return True
    expected = f"[horizon-{re.sub(r'[^A-Za-z0-9_-]', '', str(task_id))}]"
    return expected in (name or str(task.get("name") or ""))


def remove_empty_legacy_task_dir(local_path: Path) -> None:
    """Drop a now-empty legacy horizon-<task_id> folder; never the shared
    horizon directory and never a folder that still holds files."""
    parent = local_path.parent
    if parent.name.startswith("horizon-"):
        try:
            parent.rmdir()
        except OSError:
            pass



def gopeed_progress(task: dict[str, Any]) -> tuple[int | None, float | None]:
    progress = task.get("progress") if isinstance(task.get("progress"), dict) else {}
    downloaded = progress.get("downloaded", progress.get("downloadedSize", task.get("downloaded", task.get("downloadedSize"))))
    speed = progress.get("speed", task.get("speed", task.get("downloadSpeed")))
    try:
        downloaded = int(downloaded) if downloaded is not None else None
    except (TypeError, ValueError):
        downloaded = None
    try:
        speed = float(speed) if speed is not None else None
    except (TypeError, ValueError):
        speed = None
    return downloaded, speed


def _apply_progress(item: dict[str, Any], downloaded: int | None, speed: float | None, total: int | None) -> None:
    if total:
        item["total_size"] = total
    if downloaded is not None:
        item["downloaded"] = downloaded
        item["progress_available"] = True
    if speed is not None:
        item["speed"] = speed
    size = int(item.get("total_size") or item.get("size") or 0)
    if downloaded is not None and speed and speed > 0 and size > downloaded:
        item["eta_seconds"] = round((size - downloaded) / speed)


async def enrich_gopeed_progress(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """给下载中任务补 Gopeed 实时速度/已下载/剩余时间。

    插件队列不存 gopeed_task_id,按任务名(= planned_name/upload_name)匹配;
    有 id 时优先 id。匹配不到就不显示进度,不编造。"""
    candidates = [x for x in items if x.get("status") == "downloading"]
    if not candidates:
        return items
    if MOCK_DATA:
        for item in candidates:
            progress = MOCK_GOPEED_TASKS.get(str(item.get("gopeed_task_id") or ""))
            if progress:
                _apply_progress(item, progress["downloaded"], progress["speed"], int(item.get("size") or 0))
        return items
    if not GOPEED_TOKEN:
        return items
    headers = {"X-Api-Token": GOPEED_TOKEN}
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(f"{GOPEED_BASE_URL}/api/v1/tasks", headers=headers)
            response.raise_for_status()
            tasks = flatten_gopeed_tasks(response.json())
    except (httpx.HTTPError, ValueError) as exc:
        logging.warning("Gopeed 进度暂不可用: %s", exc)
        return items
    by_id = {str(t.get("id", t.get("taskId", ""))): t for t in tasks}
    by_name: dict[str, dict[str, Any]] = {}
    for task in tasks:
        name = str(task.get("name") or (task.get("meta") or {}).get("opts", {}).get("name") or "")
        if name and task.get("status") in {"running", "pause", "wait"}:
            by_name.setdefault(name, task)
    for item in candidates:
        task = by_id.get(str(item.get("gopeed_task_id") or ""))
        if task is None:
            for key in ("planned_name", "upload_name", "name"):
                task = by_name.get(str(item.get(key) or ""))
                if task is not None:
                    break
        if task is None:
            continue
        downloaded, speed = gopeed_progress(task)
        if not item.get("task_time"):
            for time_key in ("createdAt", "createTime", "created_at", "updatedAt", "updated_at", "startTime", "startedAt", "start_time"):
                parsed_time = parse_task_time(task.get(time_key))
                if parsed_time:
                    item["task_time"] = parsed_time
                    break
        res = (task.get("meta") or {}).get("res") or {}
        total = res.get("size") or task.get("size")
        try:
            total = int(total) if total else None
        except (TypeError, ValueError):
            total = None
        _apply_progress(item, downloaded, speed, total)
    return items


# --- 上传速度估算 -----------------------------------------------------------
# CD2 复制没有可查的任务速度接口(其 Web API 需登录且未映射),用「最近
# 完成上传的字节数 / 时间窗」估算吞吐,前端标注为估算,不冒充实时速度。
_upload_seen: dict[str, float] = {}
_upload_done_events: list[tuple[float, int]] = []
UPLOAD_EST_WINDOW = 900  # 15 分钟


def _item_key(item: dict[str, Any]) -> str:
    return str(item.get("id") or item.get("planned_name") or item.get("name") or "")


def track_upload_completions(items: list[dict[str, Any]]) -> None:
    now = time.time()
    for item in items:
        key = _item_key(item)
        if not key:
            continue
        if item.get("status") in {"pending_upload", "uploading"}:
            _upload_seen.setdefault(key, now)
        elif item.get("status") == "done" and key in _upload_seen:
            _upload_done_events.append((now, int(item.get("size") or 0)))
            del _upload_seen[key]
    cutoff = now - UPLOAD_EST_WINDOW
    _upload_done_events[:] = [e for e in _upload_done_events if e[0] >= cutoff]
    for key in [k for k, at in _upload_seen.items() if at < cutoff]:
        del _upload_seen[key]


def upload_speed_estimate() -> float:
    if not _upload_done_events:
        return 0.0
    now = time.time()
    span = max(60.0, now - _upload_done_events[0][0])
    return sum(size for _, size in _upload_done_events) / span


_cd2_dir_cache: dict[str, Any] = {"at": 0.0, "dir": DEFAULT_SETTINGS["cd2_upload_dir"]}


async def refresh_cd2_dir() -> None:
    if MOCK_DATA or time.monotonic() - _cd2_dir_cache["at"] < 120:
        return
    try:
        settings = await get_settings_data()
        if settings.get("cd2_upload_dir"):
            _cd2_dir_cache["dir"] = str(settings["cd2_upload_dir"])
    except Exception as exc:
        logging.warning("读取 cd2_upload_dir 失败,用缓存值: %s", exc)
    _cd2_dir_cache["at"] = time.monotonic()


def upload_channel_label() -> str:
    return f"CD2 复制到 {_cd2_dir_cache['dir']}"


async def get_queues_data() -> dict[str, list[dict[str, Any]]]:
    combined: list[dict[str, Any]] = list(MOCK_QUEUES) if MOCK_DATA else []
    queue_file_mtime = 0.0
    owned_rows = await asyncio.to_thread(CHANNEL_DB.list_media_tasks, 500)
    for row in owned_rows:
        public_row = {key: value for key, value in row.items() if key != "gopeed_req"}
        combined.append({
            **public_row, "id": row.get("task_id"), "title": row.get("title"), "tmdb_id": row.get("tmdb_id"),
            "media_type": row.get("media_type"), "planned_name": row.get("planned_name"), "name": row.get("planned_name"),
            "size": row.get("size"), "downloaded": row.get("downloaded"), "speed": row.get("speed"),
            "status": row.get("status"), "gopeed_task_id": row.get("gopeed_task_id"), "task_time": row.get("created_at"),
            "_source": "视界", "_kind": "upload" if row.get("status") in {"pending_upload", "uploading"} else "download",
        })
    for confirmation in await asyncio.to_thread(CHANNEL_DB.list_match_confirmations, 500):
        combined.append({
            **confirmation,
            "id": f"match:{confirmation.get('channel_id')}:{confirmation.get('message_id')}",
            "task_id": f"match:{confirmation.get('channel_id')}:{confirmation.get('message_id')}",
            "title": str(confirmation.get("title") or "待确认匹配"),
            "name": str(confirmation.get("title") or "待确认匹配"),
            "planned_name": str(confirmation.get("title") or "待确认匹配"),
            "status": "waiting",
            "task_time": confirmation.get("date") or confirmation.get("created_at"),
            "_kind": "download", "_source": "频道匹配", "_task_type": "match_confirmation",
            "candidate_items": confirmation.get("match_candidates") or [],
        })
    items = [normalize_queue_item(x) for x in combined]
    for item in items:
        item.setdefault("title", item.get("planned_name") or item.get("name") or "未命名任务")
        item.setdefault("year", 0)
        key = ":".join((str(item.get("gopeed_task_id") or item.get("task_id") or ""), str(item.get("planned_name") or item.get("upload_name") or item.get("name") or ""), str(item.get("tmdb_id") or ""), str(item.get("season") or ""), str(item.get("episode") or "")))
        if not item.get("task_time"):
            item["task_time"] = await asyncio.to_thread(CHANNEL_DB.observe_task, key or f"{item.get('title')}:{item.get('size')}")
    items = await enrich_gopeed_progress(items)
    fallback_time = datetime.fromtimestamp(queue_file_mtime, timezone.utc).isoformat() if queue_file_mtime else ""
    for item in items:
        if not item.get("task_time"):
            key = ":".join((str(item.get("gopeed_task_id") or item.get("task_id") or ""), str(item.get("planned_name") or item.get("upload_name") or item.get("name") or ""), str(item.get("tmdb_id") or ""), str(item.get("season") or ""), str(item.get("episode") or "")))
            item["task_time"] = fallback_time or await asyncio.to_thread(CHANNEL_DB.observe_task, key or f"{item.get('title')}:{item.get('size')}")
    await refresh_cd2_dir()
    track_upload_completions(items)
    est = upload_speed_estimate()
    for item in items:
        if item.get("status") in {"pending_upload", "uploading"}:
            item["upload_channel"] = upload_channel_label()
            if est > 0:
                item["upload_speed_est"] = est
                if item.get("size"):
                    item["upload_eta_seconds"] = round(int(item["size"]) / est)
    return {"download": items, "upload": [dict(item) for item in items]}


_TASK_CREATE_LOCK = asyncio.Lock()
_EPISODE_START_LOCK = asyncio.Lock()
# Shares currently being resolved in the background; a second click (or the
# auto worker) for the same share must not start a competing Gopeed resolve.
_TRANSFER_INFLIGHT: set[str] = set()
_TASK_WORKER: asyncio.Task | None = None
_DOWNLOAD_SCHEDULER_WORKER: asyncio.Task | None = None
EPISODE_COMPARE_WINDOW_SECONDS = 300
_CN_NUMERALS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_SEASON_TOKEN = r"(?:\d{1,2}|[一二两三四五六七八九十]{1,3})"
_EPISODE_PATTERNS = (
    re.compile(r"(?i)s(?P<season>\d{1,2})\s*e(?:p)?(?P<episode>\d{1,4})"),
    re.compile(rf"(?i)(?:第\s*(?P<season>{_SEASON_TOKEN})\s*季\s*)?第\s*(?P<episode>\d{{1,4}})\s*[集话]"),
    re.compile(r"(?i)(?:^|\s)ep?\s*(?P<episode>\d{1,4})(?:$|\s)") ,
)


def _season_number(token: Any) -> int:
    """Convert an Arabic or Chinese season token (2 / 二 / 十二) to int, 0 if invalid."""
    text = str(token or "").strip()
    if text.isdigit():
        return int(text)
    if not text or any(ch not in _CN_NUMERALS and ch != "十" for ch in text):
        return 0
    if "十" in text:
        tens, _, ones = text.partition("十")
        return (_CN_NUMERALS.get(tens, 1) if tens else 1) * 10 + (_CN_NUMERALS.get(ones, 0) if ones else 0)
    return _CN_NUMERALS.get(text, 0) if len(text) == 1 else 0


def parse_title_season(title: str) -> int:
    """Season declared by a channel/message title, e.g. 第二季 / 第2季 / Season 2 / S02. 0 if none."""
    text = unicodedata.normalize("NFKC", str(title or ""))
    match = re.search(rf"第\s*({_SEASON_TOKEN})\s*季", text)
    if match:
        return _season_number(match.group(1))
    match = re.search(r"(?i)(?:season|s)\s*(\d{1,2})(?!\d)", text)
    if match:
        return int(match.group(1))
    return 0


def parse_media_episode(title: str) -> tuple[int, int]:
    text = unicodedata.normalize("NFKC", str(title or ""))
    for pattern in _EPISODE_PATTERNS:
        match = pattern.search(text)
        if match:
            try:
                # Season 0 means "not stated"; callers apply title/folder hints
                # instead of silently assuming season 1.
                season = _season_number(match.groupdict().get("season"))
                episode = int(match.groupdict().get("episode") or 0)
            except (TypeError, ValueError):
                continue
            if episode > 999:
                year_context = text[:match.start()] + " " + text[match.end():]
                year_match = re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", year_context)
                episode_text = str(match.groupdict().get("episode") or "")
                if year_match and len(episode_text) == 4 and episode_text.endswith(year_match.group(0)[-2:]):
                    episode = int(episode_text[:2])
            if 0 < episode <= 999:
                return season, episode
    return 0, 0


def parse_title_episode_max(title: str) -> tuple[int, int]:
    """Highest (season, episode) a channel title claims to contain.

    Range packs (S02E01-E08 / 全08集 / 更至8集) must report the last
    episode: judging coverage by the first episode marks a pack that
    carries a brand-new final episode as already covered.
    """
    text = unicodedata.normalize("NFKC", str(title or ""))
    season, episode = parse_media_episode(text)
    season = season or parse_title_season(text)
    best = episode
    for match in re.finditer(r"(?i)e(?:p)?\s*\d{1,4}\s*[-~至到]\s*(?:e(?:p)?\s*)?(\d{1,4})", text):
        best = max(best, int(match.group(1)))
    for pattern in (r"全\s*(\d{1,4})\s*集", r"(\d{1,4})\s*集全",
                    r"(?:更新至|更至|更)\s*(?:第\s*)?(\d{1,4})\s*集"):
        match = re.search(pattern, text)
        if match:
            best = max(best, int(match.group(1)))
    return season, best


def parse_resolved_episode_file(file: dict[str, Any], title_season_hint: int = 0) -> tuple[int, int]:
    """Parse a season and episode from a resolved share file's name or path.

    Season precedence: explicit season in the file name, then a season folder
    in the path, then the season declared by the channel message title
    (e.g. 第二季), and only then season 1. Share files often carry no season
    at all (01-第1话.mp4), so defaulting straight to 1 misfiles season 2+.
    """
    values = [unicodedata.normalize("NFKC", str(file.get(key) or "")).replace("\\", "/") for key in ("name", "path")]
    combined = "/".join(values)
    season_hint_match = re.search(rf"(?i)(?:^|[/\s])(?:s|season)\s*(\d{{1,2}})(?:[/\s]|$)|第\s*({_SEASON_TOKEN})\s*季", combined)
    folder_season = _season_number(season_hint_match.group(1) or season_hint_match.group(2)) if season_hint_match else 0
    season_hint = folder_season or int(title_season_hint or 0) or 1
    numeric_episode: int | None = None
    for text in values:
        for component in reversed([part for part in text.split("/") if part]):
            season, episode = parse_media_episode(Path(component).stem)
            if episode:
                return season or season_hint, episode
            numeric = re.match(r"^(\d{1,4})(?:[-_.\s].*)?$", Path(component).stem)
            if numeric and text == values[0]:
                numeric_episode = int(numeric.group(1))
    if numeric_episode is not None:
        return season_hint, numeric_episode
    episode_match = re.search(r"(?i)s(?P<season>\d{1,2})\s*e(?:p)?(?P<episode>\d{1,4})", unicodedata.normalize("NFKC", values[0]))
    if episode_match:
        episode_text = episode_match.group("episode")
        year_context = " ".join(values[1:] + [values[0][:episode_match.start()], values[0][episode_match.end():]])
        year_match = re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", year_context)
        if len(episode_text) == 4 and year_match and episode_text.endswith(year_match.group(0)[-2:]):
            episode = int(episode_text[:2])
            if episode > 0:
                return int(episode_match.group("season") or 1), episode
    return 0, 0


def _media_info_parts(metadata: dict[str, Any] | None) -> list[str]:
    if not metadata:
        return []
    streams = metadata.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    parts: list[str] = []
    width = int(video.get("width") or 0)
    if width >= 3800:
        parts.append("2160p")
    elif width >= 2500:
        parts.append("1440p")
    elif width >= 1900:
        parts.append("1080p")
    elif width >= 1200:
        parts.append("720p")
    elif width > 0:
        parts.append("480p")
    transfer = str(video.get("color_transfer") or "")
    if transfer in {"smpte2084", "arib-std-b67"}:
        parts.append("HDR")
    codec = str(video.get("codec_name") or "").lower()
    codec_map = {"hevc": "H.265", "h264": "H.264", "av1": "AV1", "vp9": "VP9", "mpeg4": "MPEG4"}
    if codec in codec_map:
        parts.append(codec_map[codec])
    pix = str(video.get("pix_fmt") or "")
    if "10" in pix:
        parts.append("10-bit")
    rate = str(video.get("avg_frame_rate") or video.get("r_frame_rate") or "")
    try:
        num, den = rate.split("/")
        fps = round(int(num) / int(den)) if int(den) else 0
    except (ValueError, ZeroDivisionError):
        fps = 0
    if fps >= 50:
        parts.append(f"{fps}fps")
    acodec = str(audio.get("codec_name") or "").lower()
    channels = int(audio.get("channels") or 0)
    layout = {8: "7.1", 6: "5.1", 2: "2.0", 1: "1.0"}.get(channels, "")
    audio_map = {"eac3": "DDP", "ac3": "DD", "dts": "DTS", "truehd": "TrueHD", "aac": "AAC", "flac": "FLAC", "opus": "Opus"}
    if acodec in audio_map:
        parts.append(f"{audio_map[acodec]} {layout}".strip())
    return parts


def format_media_filename(title: str, year: Any, tmdb_id: Any, season: int, episode: int, extension: str, metadata: dict[str, Any] | None = None) -> str:
    safe_title = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(title or "未命名影视"))
    safe_title = re.sub(r"\s+", " ", safe_title).strip(" .") or "未命名影视"
    year_text = str(year or "").strip()
    try:
        tmdb_text = str(int(tmdb_id))
    except (TypeError, ValueError):
        tmdb_text = "0"
    ext = str(extension or "").strip()
    if ext and not ext.startswith("."):
        ext = "." + ext
    if not re.fullmatch(r"\.[A-Za-z0-9]{1,10}", ext):
        ext = ".mkv"
    info = _media_info_parts(metadata)
    if info:
        parts = [safe_title]
        if year_text:
            parts.append(year_text)
        parts.append(f"{{tmdb-{tmdb_text}}}")
        if season > 0 and episode > 0:
            parts.append(f"S{season:02d}E{episode:02d}")
            parts.append(f"第{episode}集")
        elif episode > 0:
            parts.append(f"E{episode:02d}")
        parts.extend(info)
        return ".".join(parts) + ext
    parts = [f"{safe_title} ({year_text})" if year_text else safe_title, f"{{tmdb-{tmdb_text}}}"]
    if season > 0 and episode > 0:
        parts.append(f"S{season:02d}E{episode:02d}")
    elif episode > 0:
        parts.append(f"E{episode:02d}")
    return " ".join(parts) + ext


def task_dedupe_key(tmdb_id: int, media_type: str, season: int, episode: int, source_url: str) -> str:
    if tmdb_id > 0 and media_type == "tv" and episode > 0:
        return f"tmdb:{tmdb_id}:s{season or 1}:e{episode}"
    if tmdb_id > 0:
        return f"tmdb:{tmdb_id}:feature"
    return "url:" + hashlib.sha256(source_url.encode("utf-8")).hexdigest()


def gopeed_task_id(payload: Any) -> str:
    if isinstance(payload, str):
        return payload.strip()
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, str):
            return data.strip()
        if isinstance(data, dict):
            return str(data.get("id") or data.get("task_id") or data.get("taskId") or "").strip()
        return str(payload.get("id") or payload.get("task_id") or payload.get("taskId") or "").strip()
    return ""


GOPEED_QUARK_EXTENSION_ID = "Gwkang@gopeed-extension-quark"
GOPEED_QUARK_EXTENSION_IDS = (GOPEED_QUARK_EXTENSION_ID, "muyan556@gopeed-extension-quark")
GOPEED_QUARK_FILE_LIMIT = 2000


def gopeed_data(payload: Any) -> Any:
    if isinstance(payload, dict) and "code" in payload:
        if int(payload.get("code") or 0) != 0:
            raise HTTPException(status_code=502, detail=f"Gopeed API 失败: {str(payload.get('msg') or payload.get('message') or '未知错误')[:300]}")
        return payload.get("data") if "data" in payload else payload
    return payload


async def gopeed_request(method: str, path: str, payload: Any = None, timeout: float = 120) -> Any:
    headers = {"X-Api-Token": GOPEED_TOKEN} if GOPEED_TOKEN else {}
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.request(method, f"{GOPEED_BASE_URL}{path}", headers=headers, json=payload)
        if response.status_code >= 400:
            logging.warning("Gopeed API failed method=%s path=%s status=%s", method, path, response.status_code)
            raise HTTPException(status_code=502, detail=f"Gopeed {method} {path} 返回 HTTP {response.status_code}")
        if not response.content:
            return {}
        result = response.json()
        if method == "GET" and path == "/api/v1/tasks":
            if response.status_code != 200 or "content-range" in response.headers:
                raise HTTPException(status_code=503, detail="Gopeed 未返回完整任务列表")
            # Keep the envelope so pagination and error flags can be checked.
            return result
        return gopeed_data(result)
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        logging.warning("Gopeed API request failed method=%s path=%s error=%s", method, path, type(exc).__name__)
        raise HTTPException(status_code=502, detail=f"无法连接 Gopeed（{type(exc).__name__}）") from exc
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Gopeed 返回数据格式无效") from exc


async def ensure_gopeed_quark_file_limit(minimum: int = GOPEED_QUARK_FILE_LIMIT) -> None:
    extensions = await gopeed_request("GET", "/api/v1/extensions", timeout=15)
    if isinstance(extensions, dict):
        extensions = extensions.get("extensions") or extensions.get("list") or []
    if not isinstance(extensions, list):
        raise HTTPException(status_code=502, detail="Gopeed 扩展列表格式无效")
    supported = [
        item for item in extensions
        if isinstance(item, dict) and item.get("identity") in GOPEED_QUARK_EXTENSION_IDS
    ]
    if not supported:
        raise HTTPException(status_code=503, detail="Gopeed 未安装支持的夸克扩展，无法递归解析分享目录")
    for extension in supported:
        identity = str(extension["identity"])
        extension_settings = extension.get("settings") if isinstance(extension.get("settings"), list) else []
        setting = next((item for item in extension_settings if isinstance(item, dict) and item.get("name") == "max_file_count"), None)
        try:
            current_limit = int(setting.get("value") or 0) if setting else 0
        except (TypeError, ValueError):
            current_limit = 0
        if setting is not None and (current_limit == 0 or current_limit >= minimum):
            continue
        # Only update the file cap. Cookies and other extension settings stay untouched.
        await gopeed_request(
            "PUT", f"/api/v1/extensions/{urllib.parse.quote(identity, safe='')}/settings",
            {"settings": {"max_file_count": str(minimum)}}, timeout=15,
        )
        logging.info("Gopeed Quark extension max_file_count raised identity=%s limit=%s", identity, minimum)


async def resolve_gopeed_quark_share(source_url: str) -> tuple[str, list[dict[str, Any]]]:
    try:
        return await _resolve_gopeed_quark_share_once(source_url)
    except HTTPException as exc:
        # The extension holds a per-link lock for 120s; a resolve killed at
        # Gopeed's 60s deadline leaves that lock behind, so an immediate
        # retry just waits on the stale lock and deadlines again. Wait for
        # the lock to expire, then retry once. Callers run this in the
        # background, never inside an HTTP request.
        if "context deadline" not in str(exc.detail):
            raise
        logging.info("Gopeed 解析超时，等扩展同链接锁过期后重试一次")
        await asyncio.sleep(65)
        return await _resolve_gopeed_quark_share_once(source_url)


async def _resolve_gopeed_quark_share_once(source_url: str) -> tuple[str, list[dict[str, Any]]]:
    await ensure_gopeed_quark_file_limit()
    result = await gopeed_request("POST", "/api/v1/resolve", {"req": {"url": source_url}}, timeout=300)
    if not isinstance(result, dict):
        raise HTTPException(status_code=502, detail="Gopeed 分享解析返回格式无效")
    response_layers = [result]
    nested = result.get("data")
    if isinstance(nested, dict):
        response_layers.append(nested)
        deeper = nested.get("data")
        if isinstance(deeper, dict):
            response_layers.append(deeper)
    resource = next((layer.get("res") or layer.get("resource") for layer in response_layers if isinstance(layer.get("res") or layer.get("resource"), dict)), None)
    files = resource.get("files") if isinstance(resource, dict) else None
    resolved_id = next((str(layer.get("id") or layer.get("rid") or "").strip() for layer in response_layers if layer.get("id") or layer.get("rid")), "")
    if not isinstance(files, list):
        raise HTTPException(status_code=502, detail="Gopeed 扩展没有返回完整的分享文件列表")
    files = [item for item in files if isinstance(item, dict)]
    file_count = len(files)
    if file_count < 205 and "094d52802c52" in source_url:
        if resolved_id:
            release_path = f"/api/v1/resolve/{urllib.parse.quote(resolved_id, safe='')}"
            try:
                await gopeed_request("DELETE", release_path, timeout=15)
            except HTTPException:
                pass
        raise HTTPException(status_code=502, detail=f"夸克扩展只解析到 {file_count} 个文件，目标分享应有 205 个；未创建下载任务。请检查子目录递归/分页或扩展设置。")
    if file_count == 0:
        raise HTTPException(status_code=400, detail="夸克分享中没有可下载文件")
    return resolved_id, files


async def submit_gopeed_resolved_task(resolved_id: str, name: str, download_path: str | None = None) -> str:
    payload = {"rid": resolved_id, "opts": {"name": name, "path": download_path or horizon_download_path()}}
    result = await gopeed_request("POST", "/api/v1/tasks", payload, timeout=30)
    task_id = gopeed_task_id(result)
    if not task_id:
        raise HTTPException(status_code=502, detail="Gopeed 没有返回任务 ID")
    return task_id


async def submit_gopeed_resolved_file(req: Any, name: str, download_path: str | None = None) -> str:
    result = await gopeed_request("POST", "/api/v1/tasks", {"req": req, "opts": {"name": name, "path": download_path or horizon_download_path()}}, timeout=30)
    task_id = gopeed_task_id(result)
    if not task_id:
        raise HTTPException(status_code=502, detail="Gopeed 没有返回任务 ID")
    return task_id


async def submit_gopeed_task(source_url: str, name: str, download_path: str | None = None) -> str:
    resolved_id, files = await resolve_gopeed_quark_share(source_url)
    logging.info("Gopeed Quark share resolved files=%s", len(files))
    if not resolved_id:
        raise HTTPException(status_code=502, detail="Gopeed resolve 未返回 ID，无法创建整包任务")
    try:
        return await submit_gopeed_resolved_task(resolved_id, name, download_path)
    except Exception:
        try:
            await gopeed_request("DELETE", f"/api/v1/resolve/{urllib.parse.quote(resolved_id, safe='')}", timeout=15)
        except HTTPException:
            pass
        raise


def is_quark_share_url(value: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(value)
    except ValueError:
        return False
    host = (parsed.hostname or "").casefold()
    return parsed.scheme == "https" and (host == "pan.quark.cn" or host.endswith(".quark.cn")) and bool(re.match(r"^/s/[^/]+", parsed.path))


async def task_embl_missing_gate(tmdb_id: int, media_type: str, season: int, episode: int) -> tuple[bool, str]:
    if media_type != "tv" or episode <= 0 or tmdb_id <= 0:
        return True, ""
    try:
        result = await get_emby_missing_data(media_type, tmdb_id)
    except HTTPException:
        return True, "Emby 缺集信息暂不可用，未按 Emby 状态阻止任务"
    if not result.get("configured") or not result.get("matched") or result.get("error"):
        return True, "Emby 缺集状态不可用，按任务去重继续"
    missing = {(int(item.get("season") or 0), int(item.get("episode") or 0)) for item in result.get("missing", []) if isinstance(item, dict)}
    if (season or 1, episode) not in missing:
        return False, "Emby 已有该集，不重复下载"
    return True, ""


async def _start_pending_episode_downloads_locked() -> int:
    """Submit pending per-episode requests while download and disk limits allow."""
    try:
        settings = await get_settings_data()
        limit = max(1, int(settings.get("max_downloads") or DEFAULT_SETTINGS["max_downloads"]))
    except Exception:
        limit = int(DEFAULT_SETTINGS["max_downloads"])
    rows = await asyncio.to_thread(CHANNEL_DB.list_download_scheduler_tasks)
    now = time.time()
    for row in rows:
        if row.get("stage") != "compare" or row.get("status") != "pending_download":
            continue
        # The compare window only makes sense for auto transfers, where a
        # better version of the same episode may still arrive from another
        # channel. A manual transfer is an explicit choice: start at once.
        if str(row.get("source") or "") != "auto":
            await asyncio.to_thread(CHANNEL_DB.update_media_task, str(row["task_id"]), stage="download")
            row["stage"] = "download"
            continue
        created = parse_task_time(row.get("created_at"))
        if created:
            try:
                age = now - datetime.fromisoformat(created).timestamp()
            except (TypeError, ValueError, OverflowError):
                age = EPISODE_COMPARE_WINDOW_SECONDS
            if age >= EPISODE_COMPARE_WINDOW_SECONDS:
                await asyncio.to_thread(CHANNEL_DB.update_media_task, str(row["task_id"]), stage="download")
                row["stage"] = "download"
    # Only reconciliation can release a submission slot. Age alone does not
    # tell us whether the remote accepted the request during an outage.
    active_count = sum(row["status"] in {"downloading", "pending_reconciliation"} for row in rows)
    remaining = max(0, limit - active_count)
    if not remaining:
        return 0
    pending = [row for row in reversed(rows) if row.get("stage") == "download" and row.get("status") == "pending_download" and not row.get("gopeed_task_id")]
    started = 0
    _settings = await get_settings_data()
    try:
        reserve = max(0, int(float(_settings.get("disk_reserve_gb") or 20))) * 1024**3
    except (TypeError, ValueError):
        reserve = 20 * 1024**3
    for row in pending:
        if started >= remaining:
            break
        try:
            free = shutil.disk_usage(DOWNLOADS_DIR).free
        except OSError:
            logging.warning("无法读取下载盘剩余空间，暂停启动新下载")
            break
        required = max(0, int(row.get("size") or 0))
        if free - required < reserve:
            logging.info("磁盘预留不足，暂停新下载 free=%s required=%s reserve=%s", free, required, reserve)
            break
        task_id = str(row.get("task_id") or "")
        try:
            req = json.loads(str(row.get("gopeed_req") or ""))
            # Persist the submission boundary before Gopeed can create a task.
            await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="pending_reconciliation", stage="submit", error="Gopeed 提交中")
            started += 1
            gopeed_name = gopeed_reconciliation_name(task_id, str(row.get("planned_name") or ""))
            gopeed_id = await submit_gopeed_resolved_file(req, gopeed_name, horizon_download_path())
            await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, gopeed_task_id=gopeed_id, status="downloading", stage="download", error="")
        except (json.JSONDecodeError, HTTPException, TypeError, OSError, sqlite3.Error) as exc:
            logging.warning("逐集 Gopeed 提交待对账 task=%s error=%s", task_id, type(exc).__name__)
            continue
    return started


async def start_pending_episode_downloads() -> int:
    async with _EPISODE_START_LOCK:
        return await _start_pending_episode_downloads_locked()


_FETCH_EMBY_MISSING = object()


async def require_emby_missing(tmdb_id: int) -> set[tuple[int, int]] | None:
    """Return missing episodes, or None when Emby has no such series (all missing).

    Fail closed only when Emby is unconfigured or unreachable; a series absent
    from the library is not an error, every episode in the share is missing.
    """
    try:
        emby = await get_emby_missing_data("tv", tmdb_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Emby 缺集状态不可用，安全起见未创建下载") from exc
    if not emby.get("configured") or emby.get("error"):
        raise HTTPException(status_code=503, detail="Emby 缺集状态不可用，安全起见未创建下载")
    if not emby.get("matched"):
        return None
    # Transfer filtering uses transferable_missing (library-absent, regardless
    # of TMDB air date): a share may already carry an episode TMDB still
    # lists as unaired, and it must not be skipped.
    items = emby.get("transferable_missing") or emby.get("missing", [])
    return {
        (int(item.get("season") or 0), int(item.get("episode") or 0))
        for item in items if isinstance(item, dict)
    }


async def require_emby_present(tmdb_id: int) -> set[tuple[int, int]] | None:
    """Episodes actually in Emby, or None when the series is absent.

    TMDB's episode_count lags behind channel shares (a finale pack can
    appear before TMDB adds the episode), so "not in the missing set"
    must not be treated as "already have it" — only presence counts.
    """
    try:
        emby = await get_emby_missing_data("tv", tmdb_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Emby 缺集状态不可用，安全起见未创建下载") from exc
    if not emby.get("configured") or emby.get("error"):
        raise HTTPException(status_code=503, detail="Emby 缺集状态不可用，安全起见未创建下载")
    if not emby.get("matched"):
        return None
    return {
        (int(item.get("season") or 0), int(item.get("episode") or 0))
        for item in emby.get("present", []) if isinstance(item, dict)
    }


async def enqueue_episode_share(
    *, source_url: str, title: str, tmdb_id: int, year: str, channel_id: str,
    message_id: int | None, source: str, resolved_files: list[dict[str, Any]],
    emby_missing: set[tuple[int, int]] | None | object = _FETCH_EMBY_MISSING,
    season_hint: int = 0,
    emby_present: set[tuple[int, int]] | None = None,
) -> dict[str, Any]:
    # emby_present=None means "unknown" (direct callers/tests): fall back to
    # the missing-set filter. create_media_transfer_task passes the real
    # presence set so TMDB-lagging episodes are not skipped.
    if emby_missing is _FETCH_EMBY_MISSING:
        emby_missing = await require_emby_missing(tmdb_id)
    rows = await asyncio.to_thread(CHANNEL_DB.episode_candidates, {tmdb_id}, source_url, source == "auto")
    active_by_episode = {
        (int(item.get("season") or 1), int(item.get("episode") or 0)): item for item in rows
    }
    # Resolve duplicates inside this share first, then merge against candidates already
    # waiting in the five-minute comparison window for the same tmdb/season/episode.
    largest: dict[tuple[int, int], dict[str, Any]] = {}
    for file in resolved_files:
        # .zip packs are filtered out entirely (Howard 2026-12-29): they
        # pile up gigabytes and fail at naming when the video inside is
        # disguised; a share with only zips creates no tasks.
        if str(file.get("name") or "").lower().endswith(".zip"):
            continue
        season, episode = parse_resolved_episode_file(file, season_hint)
        if episode <= 0:
            continue
        key = (season, episode)
        if key not in largest or int(file.get("size") or 0) > int(largest[key].get("size") or 0):
            largest[key] = file
    created: list[dict[str, int]] = []
    skipped: list[dict[str, int]] = []
    for (season, episode), file in sorted(largest.items()):
        if emby_present is not None:
            # Skip only what Emby actually has. An episode TMDB has not
            # counted yet is absent from both sets and must still transfer.
            if (season, episode) in emby_present:
                skipped.append({"season": season, "episode": episode})
                continue
        elif emby_missing is not None and (season, episode) not in emby_missing:
            skipped.append({"season": season, "episode": episode})
            continue
        existing = active_by_episode.get((season, episode))
        extension = Path(str(file.get("name") or "")).suffix
        planned_name = format_media_filename(title, year, tmdb_id, season, episode, extension)
        if existing:
            if existing.get("stage") == "compare" and int(file.get("size") or 0) > int(existing.get("size") or 0):
                await asyncio.to_thread(
                    CHANNEL_DB.update_media_task, str(existing["task_id"]),
                    gopeed_req=json.dumps(file.get("req"), ensure_ascii=False), size=int(file.get("size") or 0),
                    planned_name=planned_name, error="",
                )
                created.append({"season": season, "episode": episode})
            else:
                skipped.append({"season": season, "episode": episode})
            continue
        row = {
            "task_id": secrets.token_urlsafe(18),
            "dedupe_key": task_dedupe_key(tmdb_id, "tv", season, episode, source_url),
            "source": source, "source_url": source_url, "channel_id": channel_id, "message_id": message_id,
            "tmdb_id": tmdb_id, "media_type": "tv", "title": title, "year": year,
            "season": season, "episode": episode, "gopeed_task_id": "",
            "gopeed_req": json.dumps(file.get("req"), ensure_ascii=False), "download_path": "",
            "planned_name": planned_name, "size": int(file.get("size") or 0),
            "downloaded": 0, "speed": 0, "status": "pending_download",
            "stage": "compare" if source == "auto" else "download", "error": "",
        }
        if await asyncio.to_thread(CHANNEL_DB.create_media_task, row):
            active_by_episode[(season, episode)] = row
            created.append({"season": season, "episode": episode})
        else:
            skipped.append({"season": season, "episode": episode})
    await start_pending_episode_downloads()
    return {"created_count": len(created), "skipped_count": len(skipped), "created_episodes": created, "skipped_episodes": skipped}


async def transfer_policy_gate(*, source: str, title: str, tmdb_id: int, media_type: str) -> tuple[bool, str]:
    """自动转存只认订阅的 TMDB ID，不再按黑白名单关键字匹配。"""
    # 手动转存本身就是明确意图，不受订阅限制。
    if source in {"manual", "telegram"}:
        return True, ""
    if tmdb_id <= 0 or tmdb_id not in subscribed_tmdb_ids():
        return False, "该 TMDB 版本未订阅，不自动转存"
    return True, ""


async def create_media_transfer_task(
    *, source_url: str, title: str, tmdb_id: int = 0, media_type: str = "", year: str = "",
    season: int = 0, episode: int = 0, channel_id: str = "", message_id: int | None = None,
    source: str = "telegram", share_pw: str = "",
) -> dict[str, Any]:
    source_url = str(source_url or "").strip()
    title = str(title or "").strip()
    if not source_url or not title:
        raise HTTPException(status_code=400, detail="转存缺少分享链接或 TMDB 标题")
    if not is_quark_share_url(source_url):
        raise HTTPException(status_code=400, detail="当前视界下载链路仅接入 Gopeed 夸克扩展")
    allowed_by_policy, policy_reason = await transfer_policy_gate(source=source, title=title, tmdb_id=int(tmdb_id or 0), media_type=media_type)
    if not allowed_by_policy:
        raise HTTPException(status_code=409, detail=policy_reason)
    if source == "auto" and tmdb_id > 0 and tmdb_id not in subscribed_tmdb_ids():
        raise HTTPException(status_code=409, detail="自动转存 TMDB ID 与视界订阅版本不一致")
    if share_pw and not urllib.parse.parse_qs(urllib.parse.urlparse(source_url).query).get("pwd"):
        parsed = urllib.parse.urlparse(source_url)
        query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        query.append(("pwd", str(share_pw)))
        source_url = urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(query)))
    if not season and not episode:
        season, episode = parse_media_episode(title)
    # Season declared by the caller/title (第二季) must reach episode enqueue;
    # share file names often have no season and would default to season 1.
    season_hint = int(season or 0) or parse_title_season(title)
    tmdb_id = int(tmdb_id or 0)
    key = task_dedupe_key(tmdb_id, media_type, season, episode, source_url)
    async with _TASK_CREATE_LOCK:
        existing = await asyncio.to_thread(CHANNEL_DB.active_media_task, key)
        if existing and not (media_type == "tv" and tmdb_id > 0):
            return {**existing, "duplicate": True}
        if media_type == "tv" and tmdb_id > 0:
            emby_missing = await require_emby_missing(tmdb_id)
            emby_present = await require_emby_present(tmdb_id)
            # No all-present shortcut here: TMDB's episode_count can lag a
            # finale pack, so an empty missing set does not prove the share
            # holds nothing new. enqueue filters by actual Emby presence;
            # the auto pre-check keeps duplicate packs from reaching here.
            resolved_id, files = await resolve_gopeed_quark_share(source_url)
            try:
                result = await enqueue_episode_share(
                    source_url=source_url, title=title, tmdb_id=tmdb_id, year=year, channel_id=channel_id,
                    message_id=message_id, source=source, resolved_files=files, emby_missing=emby_missing,
                    season_hint=season_hint, emby_present=emby_present,
                )
                return {"task_id": "", "source_url": source_url, "title": title, "tmdb_id": tmdb_id,
                        "media_type": "tv", "status": "queued", "duplicate": False, **result}
            except Exception:
                if resolved_id:
                    try:
                        await gopeed_request("DELETE", f"/api/v1/resolve/{urllib.parse.quote(resolved_id, safe='')}", timeout=15)
                    except HTTPException:
                        pass
                raise
        allowed, reason = await task_embl_missing_gate(tmdb_id, media_type, season, episode)
        if not allowed:
            raise HTTPException(status_code=409, detail=reason)
        plugin_queues = await get_queues_data()
        if tmdb_id > 0 and media_type == "tv" and episode > 0:
            for candidate in [*plugin_queues.get("download", []), *plugin_queues.get("upload", [])]:
                if int(candidate.get("tmdb_id") or 0) == tmdb_id and int(candidate.get("season") or 1) == (season or 1) and int(candidate.get("episode") or 0) == episode and candidate.get("status") not in {"failed", "done"}:
                    raise HTTPException(status_code=409, detail="视界队列已有该集任务，避免重复下载")
        task_id = secrets.token_urlsafe(18)
        planned_name = format_media_filename(title, year, tmdb_id, season, episode, "mkv")
        task_name = planned_name.rsplit(".", 1)[0]
        row = {
            "task_id": task_id, "dedupe_key": key, "source": source, "source_url": source_url,
            "channel_id": channel_id, "message_id": message_id, "tmdb_id": tmdb_id or None,
            "media_type": media_type, "title": title, "year": year, "season": season, "episode": episode,
            "gopeed_task_id": "", "download_path": "", "planned_name": planned_name,
            "size": 0, "downloaded": 0, "speed": 0, "status": "pending_reconciliation", "stage": "submit", "error": "",
        }
        # A stable local task id is committed before Gopeed can create a remote task.
        # Gopeed has no request_key facility here, so uncertain results remain parked.
        inserted = await asyncio.to_thread(CHANNEL_DB.create_media_task, row)
        if not inserted:
            existing = await asyncio.to_thread(CHANNEL_DB.active_media_task, key)
            return {**(existing or {}), "duplicate": True}
        try:
            gopeed_id = await submit_gopeed_task(source_url, gopeed_reconciliation_name(task_id, planned_name), horizon_download_path())
        except Exception as exc:
            await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="pending_reconciliation", stage="submit", error=f"Gopeed 提交结果待对账（{type(exc).__name__}）")
            raise HTTPException(status_code=503, detail="Gopeed 提交结果待对账，避免重复创建任务") from exc
        await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, gopeed_task_id=gopeed_id, status="downloading", stage="download", error="")
        return {**row, "gopeed_task_id": gopeed_id, "status": "downloading", "stage": "download", "duplicate": False}


def locate_gopeed_download(task: dict[str, Any], local_task: dict[str, Any]) -> Path | None:
    meta = task.get("meta") if isinstance(task.get("meta"), dict) else {}
    opts = meta.get("opts") if isinstance(meta.get("opts"), dict) else {}
    names = [opts.get("name"), task.get("name"), local_task.get("planned_name"), local_task.get("title")]
    candidates: list[Path] = []
    directories = [DOWNLOADS_DIR / "horizon", DOWNLOADS_DIR]
    try:
        remote = Path(str(opts.get("path") or GOPEED_DOWNLOAD_PATH))
        relative = remote.relative_to(Path(GOPEED_DOWNLOAD_PATH))
        mapped = DOWNLOADS_DIR / relative
        mapped.resolve().relative_to(DOWNLOADS_DIR.resolve())
        directories.insert(0, mapped)
    except (ValueError, OSError):
        pass
    for raw_name in names:
        name = str(raw_name or "").strip()
        if not name:
            continue
        for directory in directories:
            candidates.extend([directory / name, directory / Path(name).name])
            if not Path(name).suffix:
                candidates.extend(directory.glob(glob.escape(name) + ".*"))
                candidates.extend(directory.glob(glob.escape(name) + "/**/*"))
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(DOWNLOADS_DIR.resolve())
            if resolved.is_file() and resolved.stat().st_size > 0:
                return resolved
        except (OSError, ValueError):
            continue
    return None


VIDEO_SUFFIXES = {".mkv", ".mp4", ".mov", ".m4v", ".ts", ".avi", ".webm", ".wmv", ".flv"}


def unwrap_download_archive(path: Path) -> Path:
    """频道分享常把视频打成 zip，ffprobe 认不了会卡命名堆满磁盘。
    解出包内最大视频（保留 horizon 标签名），成功后删 zip。"""
    if path.suffix.lower() != ".zip" or not zipfile.is_zipfile(path):
        return path
    with zipfile.ZipFile(path) as archive:
        members = [i for i in archive.infolist() if not i.is_dir() and Path(i.filename).suffix.lower() in VIDEO_SUFFIXES]
        if not members:
            raise RuntimeError("下载的是 zip 包，包内没有视频文件")
        member = max(members, key=lambda i: i.file_size)
        target = path.with_suffix(Path(member.filename).suffix.lower())
        if target.exists():
            raise FileExistsError("解压目标已存在，保留 zip 等待确认")
        tmp = path.with_name(path.name + ".extracting")
        try:
            with archive.open(member) as source, tmp.open("xb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
            if tmp.stat().st_size != member.file_size:
                raise RuntimeError("zip 解压大小不一致，保留 zip")
            os.replace(tmp, target)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    path.unlink()
    return target


async def ffprobe_metadata(path: Path) -> dict[str, Any]:
    try:
        process = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-show_entries", "format=format_name,duration:format_tags=title", "-show_streams", "-of", "json", str(path),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=60)
    except (OSError, asyncio.TimeoutError) as exc:
        raise RuntimeError(f"ffprobe 执行失败（{type(exc).__name__}）") from exc
    if process.returncode != 0:
        raise RuntimeError("ffprobe 无法识别下载文件")
    try:
        metadata = json.loads(stdout.decode("utf-8"))
        if not isinstance(metadata, dict) or not (metadata.get("format") or {}).get("format_name"):
            raise RuntimeError("ffprobe 未返回可识别的媒体容器")
        return metadata
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("ffprobe 返回格式无效") from exc


def reset_media_task_for_redownload(task_id: str) -> None:
    CHANNEL_DB.update_media_task(
        task_id, status="pending_download", stage="download", gopeed_task_id="",
        download_path="", downloaded=0, speed=0, error="",
    )


def media_extension(metadata: dict[str, Any], suffix: str) -> str:
    formats = str((metadata.get("format") or {}).get("format_name") or "").split(",")
    if "matroska" in formats:
        return ".mkv"
    if "webm" in formats:
        return ".webm"
    if "mp4" in formats or "mov" in formats:
        return suffix if suffix.lower() in {".mp4", ".mov", ".m4v"} else ".mp4"
    if "mpegts" in formats:
        return ".ts"
    if "avi" in formats:
        return ".avi"
    return suffix


async def _copy_file_to_shared_cloud(local_path: Path, destination: str) -> Path:
    # CloudFS starts async uploads on write. Renaming/deleting a staging file can
    # invalidate that upload, so write the final name once and retain the source.
    target = Path(destination) / local_path.name
    await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
    def copy_once() -> None:
        with local_path.open("rb") as source, target.open("xb") as output:
            shutil.copyfileobj(source, output, length=1024 * 1024)
            output.flush()
            os.fsync(output.fileno())
    await asyncio.to_thread(copy_once)
    return target


async def _finish_owned_upload(task_id: str, local_path: Path, size: int) -> None:
    row = await asyncio.to_thread(CHANNEL_DB.get_media_task, task_id)
    gopeed_id = str((row or {}).get("gopeed_task_id") or "")
    if gopeed_id:
        try:
            if gopeed_id in await _current_gopeed_tasks():
                await gopeed_request("DELETE", f"/api/v1/tasks/{urllib.parse.quote(gopeed_id, safe='')}?force=false", timeout=15)
                if gopeed_id in await _current_gopeed_tasks():
                    await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="uploading", stage="cd2_copy", error="远端上传已完成，等待清理 Gopeed 任务")
                    return
        except HTTPException as exc:
            await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="uploading", stage="cd2_copy", error=f"远端上传已完成，清理 Gopeed 任务失败: {exc.detail}")
            return
    preserve_source = bool((row or {}).get("upload_backup_path"))
    try:
        if not preserve_source and local_path.is_file():
            await asyncio.to_thread(local_path.unlink)
            await asyncio.to_thread(remove_empty_legacy_task_dir, local_path)
    except OSError as exc:
        await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="uploading", stage="cd2_copy", error=f"115 已完成但本地文件删除失败: {exc}")
        return
    await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="done", stage="done", download_path=str(local_path) if preserve_source else "", downloaded=size, speed=0, error="")


def pending_uploads_to_start(
    rows: list[dict[str, Any]], upload_limit: int, n115_states: dict[str, str],
) -> list[dict[str, Any]]:
    """Limit new CloudFS mount copies by outstanding remote 115 uploads."""
    remote_active = sum(
        1 for row in rows
        if str(row.get("stage") or "") == "cd2_copy"
        and n115_states.get(str(row.get("planned_name") or "")) not in {"done", "failed"}
    )
    available = max(0, max(1, int(upload_limit)) - remote_active)
    pending = [row for row in rows if str(row.get("stage") or "") == "upload"]
    return pending[:available]


def normalize_115_upload_state(item: dict[str, Any]) -> tuple[str, str]:
    raw_name = str(item.get("n") or item.get("name") or item.get("file_name") or "").strip()
    uploading_marker = "**..uploading"
    name = raw_name[:-len(uploading_marker)] if raw_name.casefold().endswith(uploading_marker) else raw_name
    icon = str(item.get("ico") or item.get("status") or "").casefold()
    if raw_name.casefold().endswith(uploading_marker) or icon == "uploading" or "uploading" in icon:
        return name, "uploading"
    if icon in {"error", "failed", "fail"}:
        return name, "failed"
    return name, "done"


_115_folder_id_cache: dict[str, str] = {}


async def _115_list_rows(client: httpx.AsyncClient, folder_id: str) -> list[dict[str, Any]]:
    response = await client.get(
        "https://webapi.115.com/files",
        params={"aid": 1, "cid": folder_id, "limit": 100, "offset": 0, "count_folders": 1, "show_dir": 1},
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not payload.get("state"):
        raise HTTPException(status_code=502, detail="115 文件列表未确认上传状态")
    return [item for item in (payload.get("data") or []) if isinstance(item, dict)]


async def resolve_115_upload_folder_id(env: dict[str, str], client: httpx.AsyncClient) -> str:
    """上传目录以 cd2_upload_dir 为准，按路径在 115 里逐级解析目录 ID。

    ENV_115_UPLOAD_PID 是旧的手填 ID，改上传目录后容易忘记同步，
    导致对账查错目录、任务永远卡在上传 0%。配置了
    ENV_115_CLOUDNAS_PID（/CloudNAS 挂载根在 115 的目录 ID）时
    优先按路径解析，手填 ID 只作兜底。
    """
    fallback = str(env.get("ENV_115_UPLOAD_PID") or "").strip()
    root_id = str(env.get("ENV_115_CLOUDNAS_PID") or "").strip()
    if not root_id:
        return fallback
    try:
        upload_dir = str((await get_settings_data()).get("cd2_upload_dir") or DEFAULT_SETTINGS["cd2_upload_dir"])
    except Exception:
        upload_dir = DEFAULT_SETTINGS["cd2_upload_dir"]
    parts = [part for part in Path(upload_dir).parts if part not in {"/", ""}]
    if not parts or parts[0] != "CloudNAS":
        return fallback
    cache_key = f"{root_id}:{upload_dir}"
    if cache_key in _115_folder_id_cache:
        return _115_folder_id_cache[cache_key]
    folder_id = root_id
    for segment in parts[1:]:
        match = next(
            (str(item.get("cid") or "") for item in await _115_list_rows(client, folder_id)
             if str(item.get("n") or "") == segment and item.get("cid")),
            "",
        )
        if not match:
            logging.warning("115 上传目录 %s 在 115 中找不到 %s，回退手填目录 ID", upload_dir, segment)
            return fallback
        folder_id = match
    _115_folder_id_cache[cache_key] = folder_id
    return folder_id


async def get_115_upload_states(expected_sizes: dict[str, int] | None = None) -> dict[str, str]:
    """Read the configured 115 upload folder and confirm async CloudFS uploads."""
    with DEPENDENCIES["115_uploads"].measure():
        return await _read_115_upload_states(expected_sizes)


async def _read_115_upload_states(expected_sizes: dict[str, int] | None) -> dict[str, str]:
    env = await read_horizon_env()
    cookie = str(env.get("ENV_115_COOKIES") or "").strip()
    if not cookie:
        raise HTTPException(status_code=503, detail="视界未配置 115 上传目录或 Cookie，无法确认云端上传完成")
    states: dict[str, str] = {}
    offset = 0
    page_size = 100
    headers = {"Cookie": cookie, "User-Agent": "Mozilla/5.0", "Referer": "https://115.com/"}
    async with httpx.AsyncClient(timeout=20, headers=headers) as client:
        folder_id = await resolve_115_upload_folder_id(env, client)
        if not folder_id:
            raise HTTPException(status_code=503, detail="视界未配置 115 上传目录或 Cookie，无法确认云端上传完成")
        while True:
            response = await client.get(
                "https://webapi.115.com/files",
                params={"aid": 1, "cid": folder_id, "limit": page_size, "offset": offset, "count_folders": 1, "show_dir": 1},
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not payload.get("state"):
                raise HTTPException(status_code=502, detail="115 文件列表未确认上传状态")
            rows = payload.get("data") if isinstance(payload.get("data"), list) else []
            for item in rows:
                if isinstance(item, dict):
                    name, status = normalize_115_upload_state(item)
                    if name:
                        if status == "done" and expected_sizes is not None and name in expected_sizes:
                            try:
                                size = int(item.get("s", item.get("size", -1)))
                            except (TypeError, ValueError):
                                size = -1
                            if expected_sizes[name] <= 0 or size != expected_sizes[name]:
                                status = "size_mismatch"
                        # An uploading shadow alongside a clean name still occupies a slot.
                        priorities = {"done": 0, "size_mismatch": 1, "failed": 2, "uploading": 3}
                        if priorities.get(status, 1) >= priorities.get(states.get(name, "done"), 0):
                            states[name] = status
            if len(rows) < page_size:
                break
            offset += len(rows)
    return states


async def copy_media_task_to_cd2(task_id: str, local_path: Path) -> None:
    destination = str((await get_settings_data()).get("cd2_upload_dir") or DEFAULT_SETTINGS["cd2_upload_dir"])
    await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="uploading", stage="cd2_copy", error="挂载写入已开始，等待对账", download_path=str(local_path))
    try:
        size = int(local_path.stat().st_size)
        await _copy_file_to_shared_cloud(local_path, destination)
    except OSError as exc:
        await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="pending_upload", stage="cd2_copy", error=f"挂载写入结果待对账（{type(exc).__name__}），保留本地文件，禁止自动覆盖")
        return
    await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="uploading", stage="cd2_copy", error="等待 115 云端上传完成", download_path=str(local_path), size=size, downloaded=size, speed=0)


async def _owned_download_step(row: dict[str, Any], task: dict[str, Any] | None, semaphore: asyncio.Semaphore) -> dict[str, Any] | None:
    if not task:
        # Gopeed任务消失超过10分钟判失败可重试，不再占槽僵尸。
        updated = parse_task_time(row.get("updated_at"))
        age = 0.0
        if updated:
            try: age = time.time() - datetime.fromisoformat(updated).timestamp()
            except (TypeError, ValueError, OverflowError): age = 0.0
        if age >= 600:
            await asyncio.to_thread(CHANNEL_DB.update_media_task, str(row["task_id"]), expected_updated_at=row.get("updated_at"), status="failed", stage="download", speed=0, error="Gopeed 任务已消失，点重试重新下载")
        return None
    async with semaphore:
        status = str(task.get("status") or "").casefold()
        progress, speed_value = gopeed_progress(task)
        size_value = int(((task.get("meta") or {}).get("res") or {}).get("size") or task.get("size") or row.get("size") or 0)
        update = {"downloaded": progress or 0, "speed": speed_value or 0, "size": size_value}
        if status in {"error", "failed", "fail"}:
            update.update(status="failed", stage="download", error=str(task.get("error") or task.get("errorMessage") or "Gopeed 下载失败")[:500])
            await asyncio.to_thread(CHANNEL_DB.update_media_task, str(row["task_id"]), **update)
            return None
        if status in {"pause", "paused"}:
            update.update(status="paused", stage="download", speed=0)
            await asyncio.to_thread(CHANNEL_DB.update_media_task, str(row["task_id"]), **update)
            return None
        if status not in {"done", "complete", "completed", "success", "finish"}:
            update.update(status="downloading", stage="download")
            await asyncio.to_thread(CHANNEL_DB.update_media_task, str(row["task_id"]), **update)
            return None
        path = locate_gopeed_download(task, row)
        if not path:
            update.update(status="failed", stage="download", error="Gopeed 已完成但在 /app/Downloads 找不到文件")
            await asyncio.to_thread(CHANNEL_DB.update_media_task, str(row["task_id"]), **update)
            return None
        try:
            path = await asyncio.to_thread(unwrap_download_archive, path)
            metadata = await ffprobe_metadata(path)
            extension = media_extension(metadata, path.suffix)
            final_name = format_media_filename(row.get("title") or "", row.get("year"), row.get("tmdb_id"), int(row.get("season") or 0), int(row.get("episode") or 0), extension, metadata)
            target = path.with_name(final_name)
            if target != path:
                if target.exists():
                    raise FileExistsError("规范文件名已存在，保留源文件等待确认")
                await asyncio.to_thread(os.replace, path, target)
            update.update(status="pending_upload", stage="upload", download_path=str(target), planned_name=final_name, media_metadata=json.dumps(metadata, ensure_ascii=False), size=target.stat().st_size, downloaded=target.stat().st_size, speed=0, error="")
            await asyncio.to_thread(CHANNEL_DB.update_media_task, str(row["task_id"]), **update)
            return {**row, **update}
        except (RuntimeError, OSError) as exc:
            update.update(status="failed", stage="naming", error=str(exc)[:500])
            await asyncio.to_thread(CHANNEL_DB.update_media_task, str(row["task_id"]), **update)
            return None


async def recover_owned_upload(row: dict[str, Any], cd2_available: bool, cd2_by_name: dict[str, dict[str, Any]], states: dict[str, str] | None) -> None:
    """Preserve an orphaned mount target before an explicitly requested retry."""
    task_id = str(row["task_id"])
    name = str(row.get("planned_name") or "")
    if not cd2_available or states is None:
        return
    remote = cd2_by_name.get(name)
    if remote and remote.get("status") not in {"failed", "done"}:
        await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, error="CD2 仍有活动上传，恢复请求保留待处理")
        return
    source = Path(str(row.get("download_path") or ""))
    try:
        source.resolve().relative_to(DOWNLOADS_DIR.resolve())
        if not source.is_file():
            raise FileNotFoundError("本地源文件不存在")
        if states.get(name) == "done":
            await _finish_owned_upload(task_id, source, int(row.get("size") or 0))
            return
        destination = Path(str((await get_settings_data()).get("cd2_upload_dir") or DEFAULT_SETTINGS["cd2_upload_dir"]))
        target = destination / name
        target.resolve().relative_to(destination.resolve())
        backup = Path(str(row.get("upload_backup_path") or destination / ".horizon-recovery" / task_id / name))
        backup.resolve().relative_to(destination.resolve())
        # Save the backup location before a rename can succeed with its response lost.
        if not row.get("upload_backup_path"):
            await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, upload_backup_path=str(backup), error="已确认 CD2 无活动上传，保留旧目标后恢复")
        if target.exists():
            if backup.exists():
                await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, error="旧目标与恢复备份同时存在，保留两者等待确认")
                return
            await asyncio.to_thread(backup.parent.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(os.rename, target, backup)
            # Wait for a fresh 115 listing to confirm the original name is free.
            return
        if states.get(name) == "uploading":
            await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, error="旧目标已保留，等待 115 原文件名释放后由后台重试")
            return
        await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="pending_upload", stage="upload", error="旧目标已保留，等待后台上传槽位")
    except (OSError, ValueError) as exc:
        await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, error=f"恢复待对账（{type(exc).__name__}），本地源文件及旧目标保留")


async def _owned_upload_step(
    row: dict[str, Any], semaphore: asyncio.Semaphore,
    cd2_by_name: dict[str, dict[str, Any]], n115_by_name: dict[str, str] | None = None,
    cd2_available: bool = False,
) -> None:
    async with semaphore:
        task_id = str(row["task_id"])
        stage = str(row.get("stage") or "")
        path = Path(row.get("download_path") or "")
        if stage == "upload_recovery":
            await recover_owned_upload(row, cd2_available, cd2_by_name, n115_by_name)
            return
        if stage == "upload":
            if path.is_file():
                # Older completed downloads did not persist ffprobe output.
                # A still-tagged download name must also be renamed here so
                # the [horizon-...] tag never reaches the upload.
                if not row.get("media_metadata") or "[horizon-" in path.name:
                    try:
                        path = await asyncio.to_thread(unwrap_download_archive, path)
                        metadata = await ffprobe_metadata(path)
                        final_name = format_media_filename(row.get("title") or "", row.get("year"), row.get("tmdb_id"), int(row.get("season") or 0), int(row.get("episode") or 0), media_extension(metadata, path.suffix), metadata)
                        target = path.with_name(final_name)
                        if target != path:
                            if target.exists():
                                raise FileExistsError("规范文件名已存在，保留源文件等待确认")
                            await asyncio.to_thread(os.replace, path, target)
                        path = target
                        await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, planned_name=final_name, download_path=str(path), media_metadata=json.dumps(metadata, ensure_ascii=False))
                    except (RuntimeError, OSError) as exc:
                        await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="failed", stage="naming", error=str(exc)[:500])
                        return
                await copy_media_task_to_cd2(task_id, path)
            else:
                await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="failed", stage="upload", speed=0, error="本地源文件不存在，无法上传，点重试重新下载")
            return
        name = str(row.get("planned_name") or "")
        cd2_row = cd2_by_name.get(name)
        n115_status = (n115_by_name or {}).get(name)
        if cd2_row and cd2_row.get("status") == "failed":
            await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="failed", stage="cd2_copy", error=str(cd2_row.get("error") or "CD2 上传失败")[:500])
        elif n115_status == "done":
            await _finish_owned_upload(task_id, path, int(row.get("size") or 0))
        elif n115_status is None and n115_by_name is not None and cd2_available and (not cd2_row or cd2_row.get("status") == "done"):
            # The file is gone from the 115 upload folder and CD2 has no
            # task for it: it has usually been organised into the library
            # under a new name, so the planned name will never reappear.
            # Emby presence is the truth; without it, requeue the upload
            # instead of waiting forever and holding an upload slot.
            updated = parse_task_time(row.get("updated_at"))
            age = 0.0
            if updated:
                try:
                    age = time.time() - datetime.fromisoformat(updated).timestamp()
                except (TypeError, ValueError, OverflowError):
                    age = 0.0
            # 复制撞上已存在目标（pending_upload+cd2_copy）多半是同集重复任务：
            # 立刻对账，不等 10 分钟；Emby 已有就收尾，缺集且目标已消失就重传。
            copy_blocked = str(row.get("status") or "") == "pending_upload"
            if (copy_blocked or age >= 600) and int(row.get("episode") or 0) > 0 and int(row.get("tmdb_id") or 0) > 0:
                emby = await get_emby_missing_data("tv", int(row["tmdb_id"]))
                if emby.get("configured") and not emby.get("error"):
                    missing = {
                        (int(item.get("season") or 0), int(item.get("episode") or 0))
                        for item in (emby.get("transferable_missing") or emby.get("missing", []))
                        if isinstance(item, dict)
                    }
                    if emby.get("matched") and (int(row.get("season") or 1), int(row["episode"])) not in missing:
                        await _finish_owned_upload(task_id, path, int(row.get("size") or 0))
                    elif (copy_blocked or age >= 3600) and path.is_file():
                        await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="pending_upload", stage="upload", error="115 上传目录无此文件且 Emby 未入库，等待重新上传")
        elif n115_status in {"failed", "size_mismatch"}:
            # 进恢复流程：保留旧目标后重抄，不再停在cd2_copy死等。
            await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="pending_upload", stage="upload_recovery", error="115 上传失败或大小不一致，保留旧目标后自动重传")
        elif n115_status == "uploading":
            if row.get("status") != "uploading" or row.get("error") != "等待 115 云端上传完成":
                await asyncio.to_thread(CHANNEL_DB.update_media_task, task_id, status="uploading", stage="cd2_copy", error="等待 115 云端上传完成")


async def measured_cd2_uploads(token: str) -> list[dict[str, Any]]:
    with DEPENDENCIES["cd2_uploads"].measure():
        return await asyncio.to_thread(cd2_client.get_upload_tasks, token)


async def sync_media_transfer_tasks() -> None:
    if MOCK_DATA:
        return
    await reconcile_pending_submissions()
    local_tasks = await asyncio.to_thread(CHANNEL_DB.list_active_media_tasks)
    active = [task for task in local_tasks if task.get("status") not in {"done", "failed"}]
    if not active:
        return
    try:
        settings = await get_settings_data()
    except Exception:
        settings = DEFAULT_SETTINGS
    try:
        download_limit = max(1, int(settings.get("max_downloads") or DEFAULT_SETTINGS["max_downloads"]))
        upload_limit = max(1, int(settings.get("max_uploads") or DEFAULT_SETTINGS["max_uploads"]))
    except (TypeError, ValueError):
        download_limit, upload_limit = 5, 2
    await start_pending_episode_downloads()
    local_tasks = await asyncio.to_thread(CHANNEL_DB.list_active_media_tasks)
    active = [task for task in local_tasks if task.get("status") not in {"done", "failed"}]
    download_rows = [row for row in active if str(row.get("stage") or "download") == "download" and row.get("gopeed_task_id")]
    upload_rows = [row for row in active if str(row.get("stage") or "") in {"upload", "cd2_copy", "upload_recovery"}]
    if download_rows:
        try:
            by_id = await _current_gopeed_tasks(timeout=8)
        except HTTPException as exc:
            # Keep all download states intact, but let independent uploads proceed.
            logging.warning("Gopeed queue unavailable (HTTP %s)", exc.status_code)
        else:
            download_semaphore = asyncio.Semaphore(download_limit)
            completed = await asyncio.gather(*(
                _owned_download_step(row, by_id.get(str(row.get("gopeed_task_id") or "")), download_semaphore)
                for row in download_rows
            ), return_exceptions=True)
            for result in completed:
                if isinstance(result, dict) and result.get("stage") == "upload":
                    upload_rows.append(result)
                elif isinstance(result, Exception):
                    logging.warning("owned download pipeline step failed (%s)", type(result).__name__)
    if not upload_rows:
        return
    cd2_by_name: dict[str, dict[str, Any]] = {}
    cd2_available = False
    cd2_token = await asyncio.to_thread(cd2_client.read_token, CD2_TOKEN_FILE)
    if cd2_token:
        try:
            cd2_rows = await measured_cd2_uploads(cd2_token)
            for row in cd2_rows:
                name = str(row.get("name") or "")
                if name in cd2_by_name:
                    cd2_by_name[name] = {"status": "uploading", "error": "CD2 同名上传不唯一"}
                else:
                    cd2_by_name[name] = row
            cd2_available = True
        except (grpc.RpcError, OSError, ValueError) as exc:
            logging.warning("owned CD2 queue poll failed (%s)", type(exc).__name__)
    n115_by_name: dict[str, str] | None = None
    if any(str(row.get("stage") or "") in {"cd2_copy", "upload_recovery"} for row in upload_rows):
        try:
            n115_by_name = await get_115_upload_states({str(row.get("planned_name") or ""): int(row.get("size") or 0) for row in upload_rows})
        except (HTTPException, httpx.HTTPError, ValueError) as exc:
            logging.warning("115 upload completion check unavailable (%s)", type(exc).__name__)
    rows_to_process = [row for row in upload_rows if str(row.get("stage") or "") in {"cd2_copy", "upload_recovery"}]
    rows_to_process.extend(pending_uploads_to_start(upload_rows, upload_limit, n115_by_name or {}))
    upload_semaphore = asyncio.Semaphore(upload_limit)
    results = await asyncio.gather(*(_owned_upload_step(row, upload_semaphore, cd2_by_name, n115_by_name, cd2_available) for row in rows_to_process), return_exceptions=True)
    for result in results:
        if isinstance(result, Exception):
            logging.warning("owned upload pipeline step failed (%s)", type(result).__name__)


def _row_is_fresh(row: dict[str, Any]) -> bool:
    try:
        from datetime import datetime, timezone, timedelta
        dt = datetime.fromisoformat(str(row.get("date") or "").replace("Z", "+00:00"))
        return datetime.now(timezone.utc) - dt < timedelta(minutes=10)
    except Exception:
        return False


async def auto_transfer_channel_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Submit newly matched subscribed messages to the owned task chain."""
    if not rows:
        return []
    current = await get_settings_data()
    _, subscriptions = await load_canonical_subscriptions(current)
    subscribed_ids = {int(entry.get("tmdb_id") or 0) for entry in subscriptions if int(entry.get("tmdb_id") or 0) > 0}
    submitted: list[dict[str, Any]] = []
    # 按剧预检：缺集已齐、或缺集已被活跃/刚完成任务覆盖的，整批标记不解析分享。
    # 否则积压的几百条重复消息每条解析几十秒，一轮跑不完，新集一直等。
    covered_tmdb: dict[int, tuple[int, int]] = {}
    uncovered_by_tmdb: dict[int, set[tuple[int, int]]] = {}
    tv_ids = {int(r.get("tmdb_id") or 0) for r in rows if str(r.get("media_type") or "") == "tv"} & subscribed_ids
    if tv_ids:
        covered_episodes: dict[int, set[tuple[int, int]]] = {}
        for item in await asyncio.to_thread(CHANNEL_DB.episode_candidates, tv_ids):
            covered_episodes.setdefault(item["tmdb_id"], set()).add(
                (int(item.get("season") or 1), int(item.get("episode") or 0))
            )
        for tid in tv_ids:
            try:
                # 用已播缺集判断：transferable 含未播未来集，永远不齐，
                # 拿它做覆盖判断整批都盖不住。
                emby = await get_emby_missing_data("tv", tid)
            except Exception:
                continue
            if not emby.get("configured") or emby.get("error"):
                continue
            missing = {(int(i.get("season") or 0), int(i.get("episode") or 0)) for i in emby.get("missing", []) if isinstance(i, dict)}
            aired_max = max(missing | {(int(i.get("season") or 0), int(i.get("episode") or 0)) for i in emby.get("present", []) if isinstance(i, dict)}, default=(0, 0))
            if not missing:
                covered_tmdb[tid] = aired_max
                continue
            active_eps = covered_episodes.get(tid, set())
            uncovered_by_tmdb[tid] = missing - active_eps
            if missing <= active_eps:
                covered_tmdb[tid] = aired_max
    attempts: dict[int, int] = {}
    submitted_tmdb: set[int] = set()
    for row in rows:
        try:
            tmdb_id = int(row.get("tmdb_id") or 0)
        except (TypeError, ValueError):
            tmdb_id = 0
        if tmdb_id <= 0 or tmdb_id not in subscribed_ids:
            continue
        _s, _e = parse_title_episode_max(str(row.get("title") or ""))
        _covered = tmdb_id in covered_tmdb and not (_e and (_s or 1, _e) > covered_tmdb[tmdb_id])
        if _covered or (tmdb_id in submitted_tmdb and (attempts.get(tmdb_id, 0) >= 3 or not uncovered_by_tmdb.get(tmdb_id))):
            await asyncio.to_thread(CHANNEL_DB.mark_auto_processed, str(row.get("channel_id") or ""), int(row.get("message_id") or 0))
            continue
        attempts[tmdb_id] = attempts.get(tmdb_id, 0) + 1
        season, episode = parse_media_episode(str(row.get("title") or ""))
        # matched_title strips 第二季 etc.; keep the raw title's season.
        season = season or parse_title_season(str(row.get("title") or ""))
        media_type = str(row.get("media_type") or "")
        if media_type != "tv":
            allowed, reason = await task_embl_missing_gate(tmdb_id, media_type, season, episode)
            if not allowed:
                logging.info("自动转存跳过 title=%s channel=%s channel_id=%s tmdb_id=%s message_id=%s reason=%s", row.get("matched_title") or row.get("title") or "", CHANNEL_DB.channel_label(row.get("channel_id")), row.get("channel_id"), tmdb_id, row.get("message_id"), reason)
                continue
        try:
            task = await create_media_transfer_task(
                source_url=str(row.get("link") or ""), title=str(row.get("matched_title") or row.get("title") or ""),
                tmdb_id=tmdb_id, media_type=str(row.get("media_type") or ""), year=str(row.get("matched_year") or ""),
                season=season, episode=episode, channel_id=str(row.get("channel_id") or ""),
                message_id=int(row.get("message_id") or 0) or None, source="auto",
            )
            submitted.append(task)
            if int(task.get("created_count") or 0) > 0:
                submitted_tmdb.add(tmdb_id)
                for _ep in task.get("created_episodes") or []:
                    uncovered_by_tmdb.get(tmdb_id, set()).discard((int(_ep.get("season") or 1), int(_ep.get("episode") or 0)))
            # 建了任务或判定集已齐/重复：标记已处理，不再每轮重扫重解析。
            # Emby 不可用(503)/解析失败走异常分支不标记，下轮重试。
            await asyncio.to_thread(CHANNEL_DB.mark_auto_processed, str(row.get("channel_id") or ""), int(row.get("message_id") or 0))
        except HTTPException as exc:
            logging.info("自动转存跳过 title=%s channel=%s channel_id=%s message_id=%s reason=%s", row.get("matched_title") or row.get("title") or "", CHANNEL_DB.channel_label(row.get("channel_id")), row.get("channel_id"), row.get("message_id"), exc.detail)
        except Exception as exc:
            logging.warning("自动转存处理失败 title=%s channel=%s channel_id=%s message_id=%s error=%s", row.get("matched_title") or row.get("title") or "", CHANNEL_DB.channel_label(row.get("channel_id")), row.get("channel_id"), row.get("message_id"), type(exc).__name__)
    return submitted


_CHANNEL_AUTO_WORKER: asyncio.Task | None = None


async def _channel_auto_transfer_cycle() -> None:
    state = await asyncio.to_thread(read_phase1_state)
    settings = await get_settings_data()
    channel_ids = parse_channel_list(settings.get("monitor_channels"))
    if channel_ids and settings.get("enable_channel_monitor", True):
        await sync_channel_database(channel_ids)
        # Retry older unmatched rows too, not only the newest 50 the
        # sync just re-checked (throttled inside).
        ensure_unmatched_tmdb_backfill()
        if auto_transfer_enabled(state):
            # 未处理扫描而非游标差集：重启/暂停/失败漏掉的近7天订阅消息下轮补转，
            # Emby缺集门和任务去重保证不重复下载。
            _, subscriptions = await load_canonical_subscriptions(settings)
            subscribed_ids = [int(e.get("tmdb_id") or 0) for e in subscriptions if int(e.get("tmdb_id") or 0) > 0]
            rows = await asyncio.to_thread(CHANNEL_DB.list_recent_subscribed_unprocessed, subscribed_ids, 7, 200)
            await auto_transfer_channel_rows(rows)


async def channel_auto_transfer_worker() -> None:
    while True:
        try:
            with WORKERS["channels"].measure():
                await _channel_auto_transfer_cycle()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logging.exception("频道自动转存循环失败 (%s)", type(exc).__name__)
        await asyncio.sleep(300)


async def media_task_worker() -> None:
    while True:
        try:
            with WORKERS["media"].measure():
                await sync_media_transfer_tasks()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logging.exception("视界任务同步失败 (%s)", type(exc).__name__)
        await asyncio.sleep(5)


async def download_scheduler_cycle() -> int:
    """Release due downloads independently of upload progress sync.

    sync_media_transfer_tasks() gathers upload steps that copy whole files
    into the CloudNAS mount; that copy can legitimately take minutes. When
    download release lived only inside that loop, a long copy also froze
    the five-minute compare pool and every queued download behind it, with
    no error anywhere. This cycle only reconciles Gopeed submissions and
    starts due downloads, so its longest step is a timed Gopeed request.
    _EPISODE_START_LOCK keeps it from racing the sync loop's own call.
    """
    await reconcile_pending_submissions()
    return await start_pending_episode_downloads()


async def download_scheduler_worker() -> None:
    while True:
        try:
            with WORKERS["download_scheduler"].measure():
                await download_scheduler_cycle()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logging.exception("视界下载调度失败 (%s)", type(exc).__name__)
        await asyncio.sleep(5)


@app.on_event("startup")
async def start_media_task_worker() -> None:
    global _TASK_WORKER, _DOWNLOAD_SCHEDULER_WORKER, _CHANNEL_AUTO_WORKER, _TTD_SYNC_WORKER
    if _TTD_SYNC_WORKER is None or _TTD_SYNC_WORKER.done():
        _TTD_SYNC_WORKER = asyncio.create_task(ttd_sync_worker())
    wake_ai_queue()
    interrupted = await asyncio.to_thread(CHANNEL_DB.get_identification_job)
    if interrupted and not str(interrupted.get('job_id')).startswith('single-') and (
            interrupted.get('status') == 'running' or interrupted.get('stage') == 'interrupted'):
        global _unmatched_tmdb_task
        _unmatched_tmdb_task = asyncio.create_task(backfill_unmatched_channel_messages(bool(interrupted.get('retry_failed'))))
    startup_session = CONFIG_DIR / "tg_session.session"
    if startup_session.exists():
        try:
            await copy_tg_session_to_writable(startup_session, "startup")
            logging.info("已将视界 Telegram session 复制到可写 secrets 目录")
        except OSError as exc:
            logging.warning("复制视界 Telegram session 失败: %s", type(exc).__name__)
    if _TASK_WORKER is None or _TASK_WORKER.done():
        _TASK_WORKER = asyncio.create_task(media_task_worker())
    if _DOWNLOAD_SCHEDULER_WORKER is None or _DOWNLOAD_SCHEDULER_WORKER.done():
        _DOWNLOAD_SCHEDULER_WORKER = asyncio.create_task(download_scheduler_worker())
    if _CHANNEL_AUTO_WORKER is None or _CHANNEL_AUTO_WORKER.done():
        _CHANNEL_AUTO_WORKER = asyncio.create_task(channel_auto_transfer_worker())
    # hdhaven 浏览器不预热：免费版只有 1 个并发会话，常驻预热会堵死登录；
    # 登录时临时开、用完立刻释放（见 hdhaven_login._BrowserSession）。


@app.on_event("shutdown")
async def stop_media_task_worker() -> None:
    global _TASK_WORKER, _DOWNLOAD_SCHEDULER_WORKER, _CHANNEL_AUTO_WORKER, _TTD_SYNC_WORKER
    workers = [task for task in (_TASK_WORKER, _DOWNLOAD_SCHEDULER_WORKER, _CHANNEL_AUTO_WORKER, _TTD_SYNC_WORKER) if task]
    if _recognizer and _recognizer.worker and not _recognizer.worker.done():
        workers.append(_recognizer.worker)
    if _unmatched_tmdb_task and not _unmatched_tmdb_task.done():
        workers.append(_unmatched_tmdb_task)
    for task in workers:
        task.cancel()
    await asyncio.gather(*workers, return_exceptions=True)
    _TASK_WORKER = _DOWNLOAD_SCHEDULER_WORKER = _CHANNEL_AUTO_WORKER = _TTD_SYNC_WORKER = None


@app.get("/api/media-tasks")
async def media_tasks(request: Request):
    require_auth(request)
    rows = await asyncio.to_thread(CHANNEL_DB.list_media_tasks, 500)
    return {"items": [{**{key: value for key, value in row.items() if key != "gopeed_req"}, "id": row["task_id"], "task_time": row["created_at"], "_kind": "upload" if row.get("status") in {"pending_upload", "uploading"} else "download", "_source": "视界", "total_size": row.get("size"), "name": row.get("planned_name") or row.get("title"), "series_name": row.get("title")} for row in rows]}


@app.post("/api/media-tasks")
async def create_manual_media_task(request: Request):
    require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="任务参数格式不正确")
    task = await create_media_transfer_task(
        source_url=str(body.get("url") or ""), title=str(body.get("title") or ""),
        tmdb_id=int(body.get("tmdb_id") or 0), media_type=str(body.get("media_type") or ""),
        year=str(body.get("year") or ""), season=int(body.get("season") or 0), episode=int(body.get("episode") or 0),
        channel_id=str(body.get("channel_id") or ""), message_id=int(body.get("message_id") or 0) or None,
        source=str(body.get("source") or "manual"), share_pw=str(body.get("share_pw") or ""),
    )
    return {"ok": True, "task": task}


def parse_channel_list(raw: Any) -> list[str]:
    out: list[str] = []
    for line in str(raw or "").replace(",", "\n").splitlines():
        item = line.strip()
        if item and item not in out:
            out.append(item)
    return out


def parse_user_env(text: str) -> dict[str, str]:
    """解析 horizon.env:忽略注释/空行,值可含 =,去首尾引号。"""
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            out[key] = value
    return out


def parse_tg_proxy(env: dict[str, str]):
    """ENV_WEB_PROXY -> Telethon proxy 元组;空=直连。"""
    raw = (env.get("ENV_WEB_PROXY") or "").strip()
    if not raw:
        return None
    parts = urllib.parse.urlsplit(raw if "://" in raw else "http://" + raw)
    if not parts.hostname:
        return None
    scheme = (parts.scheme or "http").lower()
    ptype = "socks5" if scheme.startswith("socks") else "http"
    return (ptype, parts.hostname, parts.port or 7890, True, parts.username, parts.password)


QUARK_SHARE_RE = re.compile(
    r"(?:https?://)?(?:pan\.)?quark\.cn/s/[A-Za-z0-9_-]+(?:\?[^\s<>，。；]*)?",
    re.IGNORECASE,
)
SHARE_CODE_RE = re.compile(
    r"(?:提取码|访问码|取件码|密码|pwd|pass(?:word)?)\s*[:：=]?\s*([A-Za-z0-9]{4,12})",
    re.IGNORECASE,
)
TITLE_LABEL_RE = re.compile(r"(?:名称|标题|资源名|剧名|片名)\s*[:：]\s*([^\r\n]+)")


def extract_channel_title_and_link(text: str, entity_urls: list[str] | None = None) -> tuple[str, str, str]:
    """Extract a display title and Quark share URL from common channel post formats."""
    raw = text or ""
    candidates = [raw, *(entity_urls or [])]
    links: list[str] = []
    for candidate in candidates:
        for match in QUARK_SHARE_RE.finditer(candidate):
            value = match.group(0).rstrip(".,;:!?，。；：！？、)]}>")
            if value and value not in links:
                links.append(value)
    link = links[0] if links else ""
    if link and not link.lower().startswith(("http://", "https://")):
        link = "https://" + link

    code_match = SHARE_CODE_RE.search(raw)
    code = code_match.group(1) if code_match else ""
    if not code and link:
        try:
            code = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query).get("pwd", [""])[0]
        except ValueError:
            code = ""
    title_match = TITLE_LABEL_RE.search(raw)
    if title_match:
        title_source = title_match.group(1)
    else:
        bracketed = re.search(r"《([^》]{1,120})》", raw)
        if bracketed:
            # Keep the bracketed name and adjacent episode/season text from that line.
            line = next((line for line in raw.splitlines() if bracketed.group(0) in line), bracketed.group(0))
            title_source = line
        else:
            title_source = ""
            for line in raw.splitlines():
                cleaned = line.strip()
                if (
                    cleaned
                    and not QUARK_SHARE_RE.search(cleaned)
                    and not re.match(r"^(?:链接|夸克链接|分享链接)\s*[:：]", cleaned)
                    and not re.match(r"^(?:名称|标题|资源名|剧名|片名)\s*[:：]\s*$", cleaned)
                ):
                    title_source = cleaned
                    break
    title_source = QUARK_SHARE_RE.sub("", title_source)
    title_source = SHARE_CODE_RE.sub("", title_source)
    title_source = re.sub(r"^\s*(?:名称|标题|资源名|剧名|片名)\s*[:：]\s*", "", title_source)
    title_source = re.sub(r"\s+", " ", title_source).strip(" \t-—|·:：")
    title = title_source[:160].rstrip() if title_source else "未命名资源"
    return title, link, code


def detect_message_link(text: str, quark_link: str = "") -> tuple[str, str]:
    if quark_link:
        return quark_link, "quark"
    magnet = re.search(r"magnet:\?[^\s<>]+", text, re.IGNORECASE)
    if magnet:
        return magnet.group(0).rstrip("，。；,.;"), "magnet"
    ed2k = re.search(r"ed2k://[^\s<>]+", text, re.IGNORECASE)
    if ed2k:
        return ed2k.group(0).rstrip("，。；,.;"), "ed2k"
    generic = re.search(r"https?://[^\s<>，。；]+", text, re.IGNORECASE)
    if generic:
        return generic.group(0).rstrip("，。；,.;"), "url"
    return "", "unknown"


def summarize_message(message: Any) -> dict[str, Any]:
    raw_text = getattr(message, "message", None) or ""
    entity_urls = [
        str(url)
        for entity in getattr(message, "entities", None) or []
        if (url := getattr(entity, "url", None))
    ]
    markup = getattr(message, "reply_markup", None)
    for row in getattr(markup, "rows", None) or []:
        entity_urls.extend(
            str(button.url)
            for button in getattr(row, "buttons", None) or []
            if getattr(button, "url", None)
        )
    title, quark_link, extract_code = extract_channel_title_and_link(raw_text, entity_urls)
    link, link_type = detect_message_link(raw_text, quark_link)
    text = re.sub(r"\s+", " ", raw_text).strip()
    date = getattr(message, "date", None)
    return {
        "id": getattr(message, "id", None),
        "date": date.isoformat() if isinstance(date, datetime) else None,
        "text": text,
        "title": title,
        "link": link,
        "link_type": link_type,
        "extract_code": extract_code,
        "has_quark": link_type == "quark",
    }


async def fetch_tg_channels(channel_ids: list[str]) -> dict[str, dict[str, Any]]:
    """复用视界 TG 登录短暂连接:复制 session 到 /tmp 再连,拉频道名与
    最新 50 条消息后断开,不动原 session。
    整体失败抛错;单频道失败记 error 不影响其它频道。"""
    env = parse_user_env(
        await asyncio.to_thread((CONFIG_DIR / "horizon.env").read_text, encoding="utf-8")
    )
    api_id = (env.get("ENV_TG_API_ID") or "").strip()
    api_hash = (env.get("ENV_TG_API_HASH") or "").strip()
    if not api_id.isdigit() or not api_hash:
        raise RuntimeError("视界配置缺 ENV_TG_API_ID/ENV_TG_API_HASH")
    src = CONFIG_DIR / "tg_session.session"
    if not src.exists():
        raise RuntimeError("视界 TG 登录 session 不存在")
    work_dir, local = await copy_tg_session_to_writable(src, "channel-info")

    from telethon import TelegramClient

    client = TelegramClient(
        str(local.with_suffix("")), int(api_id), api_hash,
        proxy=parse_tg_proxy(env), connection_retries=2, timeout=15,
    )
    results: dict[str, dict[str, Any]] = {}
    try:
        await asyncio.wait_for(client.connect(), timeout=30)
        if not await client.is_user_authorized():
            raise RuntimeError("视界 TG 登录已失效")
        for channel in channel_ids:
            entry: dict[str, Any] = {
                "title": "", "username": "", "messages": [],
                "messages_total": 0, "status": "online", "error": "",
            }
            try:
                peer: Any = int(channel) if re.fullmatch(r"-?\d+", channel) else channel
                entity = await asyncio.wait_for(client.get_entity(peer), timeout=20)
                entry["title"] = (
                    getattr(entity, "title", None)
                    or " ".join(
                        x for x in (
                            getattr(entity, "first_name", None),
                            getattr(entity, "last_name", None),
                        ) if x
                    )
                    or ""
                )
                entry["username"] = getattr(entity, "username", None) or ""
                messages = await asyncio.wait_for(
                    client.get_messages(entity, limit=50), timeout=20
                )
                entry["messages"] = [summarize_message(m) for m in messages]
                entry["messages_total"] = len(entry["messages"])
            except Exception as exc:  # 单频道失败降级,不影响其它频道
                entry["status"] = "error"
                entry["error"] = f"{type(exc).__name__}: {exc}"[:200]
                logging.warning("频道 %s 拉取失败: %s", channel, entry["error"])
            results[channel] = entry
    finally:
        try:
            await asyncio.wait_for(client.disconnect(), timeout=10)
        except Exception:
            pass
        await asyncio.to_thread(shutil.rmtree, work_dir, ignore_errors=True)
    return results


_channel_cache: dict[str, Any] = {"key": None, "at": 0.0, "ttl": 0, "data": {}}
_channel_lock = asyncio.Lock()

_channel_db_task: asyncio.Task | None = None
_channel_db_last_started = 0.0
_channel_db_lock = asyncio.Lock()
_unmatched_tmdb_task: asyncio.Task | None = None
_tmdb_name_task: asyncio.Task | None = None
_tmdb_name_last_started = 0.0
TG_SESSION_WORK_ROOT = Path(os.getenv("TG_SESSION_WORK_ROOT", "/secrets/tg-sessions"))


async def copy_tg_session_to_writable(src: Path, purpose: str) -> tuple[Path, Path]:
    """Copy the TG session and sidecars into the writable secrets volume."""
    await asyncio.to_thread(TG_SESSION_WORK_ROOT.mkdir, parents=True, exist_ok=True, mode=0o700)
    work_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix=f"{purpose}-", dir=TG_SESSION_WORK_ROOT))
    local = work_dir / "tg_session.session"
    for suffix in ("", "-wal", "-shm", "-journal"):
        source = Path(str(src) + suffix)
        if source.exists():
            await asyncio.to_thread(shutil.copyfile, source, str(local) + suffix)
    return work_dir, local


async def canonical_match_for_existing(existing: dict[str, Any], image_base: str) -> dict[str, Any] | None:
    """Resolve an existing TMDB ID to its canonical title and year."""
    try:
        tmdb_id = int(existing.get("tmdb_id") or 0)
    except (TypeError, ValueError):
        tmdb_id = 0
    media_type = str(existing.get("media_type") or "")
    if tmdb_id <= 0 or media_type not in {"movie", "tv"}:
        return None
    cached = await asyncio.to_thread(CHANNEL_DB.get_tmdb_name_cache, media_type, tmdb_id)
    if cached and str(cached.get("title") or "").strip() and str(cached.get("year") or "").strip():
        return {"tmdb_id": tmdb_id, "media_type": media_type, "title": cached["title"], "year": cached["year"], "poster_url": existing.get("poster_url") or "", "rating": existing.get("rating")}
    try:
        payload, resolved_image_base = await tmdb_request(f"{media_type}/{tmdb_id}", {"language": "zh-CN"})
    except HTTPException:
        return None
    title = str((payload.get("title") if media_type == "movie" else payload.get("name")) or "").strip()
    release = payload.get("release_date") if media_type == "movie" else payload.get("first_air_date")
    year = str(release or "")[:4]
    if not title or not year:
        return None
    poster = tmdb_image_url(payload.get("poster_path"), resolved_image_base or image_base)
    result = {"tmdb_id": tmdb_id, "media_type": media_type, "title": title, "year": year, "poster_url": poster, "rating": payload.get("vote_average")}
    await asyncio.to_thread(CHANNEL_DB.save_tmdb_name_cache, media_type, tmdb_id, title, year)
    return result


def db_item_from_match(item: dict[str, Any], matched: dict[str, Any] | None) -> dict[str, Any]:
    result = dict(item)
    if matched:
        result.update({
            "matched_title": matched.get("matched_title") or matched.get("title"), "tmdb_id": matched.get("tmdb_id"),
            "media_type": matched.get("media_type"), "poster_url": matched.get("poster_url"),
            "rating": matched.get("rating"), "matched_year": matched.get("matched_year") or matched.get("year") or "",
            "match_status": matched.get("match_status") or "matched", "match_reason": matched.get("match_reason") or "",
            "match_candidates": matched.get("match_candidates") or [],
        })
    return result


async def match_synced_channel_message(item: dict[str, Any], existing: dict[str, Any] | None, image_base: str) -> dict[str, Any] | None:
    state = await asyncio.to_thread(read_phase1_state)
    settings = state.get("settings") if isinstance(state.get("settings"), dict) else {}
    if not settings.get("tmdb_auto_match_enabled", True):
        return None
    if existing and existing.get("match_status") == "filtered":
        return None
    if not (existing and existing.get("tmdb_id")):
        classification, reason = classify_channel_resource(str(item.get("title") or ""), str(item.get("text") or ""))
        if classification:
            return {**item, "tmdb_id":None, "match_status":classification, "match_reason":reason, "match_candidates":[]}
    subscribed = subscribed_entries_for_title(str(item.get("title") or ""))
    if existing and existing.get('tmdb_id') and subscribed:
        selected = await match_channel_rules(str(item.get("title") or ""), image_base)
        if selected:
            selected = apply_episode_evidence(selected, title_evidence(item.get('title') or '')['episode'])
        if selected and selected.get("match_status") == "needs_confirmation":
            return {**item, "tmdb_id": None, "media_type": "", "matched_title": "", "matched_year": "", "poster_url": "", "match_status": "needs_confirmation", "match_reason": selected.get("match_reason") or "版本待确认", "match_candidates": selected.get("match_candidates") or []}
        if selected and selected.get("match_status") == "matched":
            return {**item, "tmdb_id": selected["tmdb_id"], "media_type": selected["media_type"], "matched_title": selected["title"], "matched_year": selected.get("year") or "", "poster_url": selected.get("poster_url") or "", "rating": selected.get("rating"), "match_status": "matched", "match_reason": selected.get("match_reason") or ""}
    if existing and existing.get("tmdb_id"):
        needs_canonical = existing.get("matched_title") == existing.get("title") or not str(existing.get("matched_year") or "").strip()
        return await canonical_match_for_existing(existing, image_base) if needs_canonical else None
    return await match_channel_message(item, image_base, priority=0 if subscribed else (1 if item.get('_live', True) else 3))


async def store_synced_message(channel_id, item, image_base, live):
    mid = int(item.get('id') or 0)
    existing = await asyncio.to_thread(CHANNEL_DB.get_message, channel_id, mid)
    if existing and not existing['tmdb_id']:
        raw, evidence = channel_message_input(item)
        clean = clean_channel_title(raw).partition('\n')[0][:240]
        identity = (normalize_media_name(clean), clean, explicit_title_year(raw), evidence['episode'])
        if await asyncio.to_thread(CHANNEL_DB.ai_ref_matches, channel_id, mid, *identity):
            return
    matched = await match_synced_channel_message({**item, '_live': live}, existing, image_base)
    record = db_item_from_match(item, matched)
    if matched and matched.get('_ai_ticket'):
        record.update(_ai_ticket=matched['_ai_ticket'], _episode=matched['evidence']['episode'])
        if existing and existing['match_status'] == 'needs_confirmation' and not record.get('match_candidates'):
            record.update(match_status='', match_reason='')
    await asyncio.to_thread(CHANNEL_DB.upsert_message, channel_id, record)
    if record.get('_ai_ticket'):
        wake_ai_queue()


def seed_mock_channel_database() -> None:
    for channel_id, channel in mock_channels().items():
        for item in channel.get("messages", []):
            if item.get("link"):
                item = {**item, "link_type": "quark", "link_status": "ok", "matched_title": item.get("title"), "tmdb_id": item.get("tmdb_id") or None, "media_type": item.get("media_type") or "tv", "poster_url": item.get("poster_url") or "", "rating": item.get("rating")}
                CHANNEL_DB.upsert_message(channel_id, item)
        CHANNEL_DB.update_sync(channel_id, oldest_message_id=min((int(x.get("id") or 0) for x in channel.get("messages", [])), default=0), newest_message_id=max((int(x.get("id") or 0) for x in channel.get("messages", [])), default=0), backfill_complete=True, last_sync_at=CHANNEL_DB.now(), last_error="")


async def sync_channel_database(channel_ids: list[str]) -> None:
    if MOCK_DATA:
        await asyncio.to_thread(seed_mock_channel_database)
        return
    try:
        env = parse_user_env(await asyncio.to_thread((CONFIG_DIR / "horizon.env").read_text, encoding="utf-8"))
    except (OSError, UnicodeError) as exc:
        message = f"{type(exc).__name__}: {exc}"[:200]
        for channel_id in channel_ids:
            CHANNEL_DB.update_sync(channel_id, last_sync_at=CHANNEL_DB.now(), last_error=message)
        return
    api_id = (env.get("ENV_TG_API_ID") or "").strip(); api_hash = (env.get("ENV_TG_API_HASH") or "").strip()
    src = CONFIG_DIR / "tg_session.session"
    if not api_id.isdigit() or not api_hash or not src.exists():
        message = "视界 TG 登录配置或 session 不存在"
        for channel_id in channel_ids:
            CHANNEL_DB.update_sync(channel_id, last_sync_at=CHANNEL_DB.now(), last_error=message)
        return
    work_dir, local = await copy_tg_session_to_writable(src, "channel-database")
    from telethon import TelegramClient
    client = TelegramClient(str(local.with_suffix("")), int(api_id), api_hash, proxy=parse_tg_proxy(env), connection_retries=2, timeout=15)
    try:
        await asyncio.wait_for(client.connect(), timeout=30)
        if not await client.is_user_authorized(): raise RuntimeError("视界 TG 登录已失效")
        try:
            image_base = (env.get("ENV_TMDB_IMAGE_BASE_URL") or "https://image.tmdb.org/t/p").strip()
        except Exception: image_base = "https://image.tmdb.org/t/p"
        for channel_id in channel_ids:
            state = CHANNEL_DB.get_sync(channel_id); batch = 200
            try:
                peer = int(channel_id) if re.fullmatch(r"-?\d+", channel_id) else channel_id
                entity = await asyncio.wait_for(client.get_entity(peer), timeout=20)
                entity_title = (getattr(entity, "title", None) or " ".join(x for x in (getattr(entity, "first_name", None), getattr(entity, "last_name", None)) if x) or "").strip()
                entity_username = str(getattr(entity, "username", None) or "").strip()
                CHANNEL_DB.update_sync(channel_id, title=entity_title, username=entity_username)
                newest = await asyncio.wait_for(client.get_messages(entity, limit=50), timeout=20)
                for message in newest:
                    item = summarize_message(message)
                    if not item.get("link"): continue
                    await store_synced_message(channel_id, item, image_base, True)
                if state.get("backfill_complete"):
                    CHANNEL_DB.update_sync(channel_id, last_sync_at=CHANNEL_DB.now(), last_error="")
                    continue
                cursor = int(state.get("oldest_message_id") or 0)
                while True:
                    messages = [x async for x in client.iter_messages(entity, limit=batch, max_id=cursor)]
                    if not messages:
                        CHANNEL_DB.update_sync(channel_id, backfill_complete=True, last_sync_at=CHANNEL_DB.now(), last_error="")
                        break
                    for message in messages:
                        item = summarize_message(message)
                        if not item.get("link"): continue
                        await store_synced_message(channel_id, item, image_base, False)
                    oldest = min(int(getattr(message, "id", 0) or 0) for message in messages)
                    complete = len(messages) < batch
                    CHANNEL_DB.update_sync(channel_id, oldest_message_id=oldest, newest_message_id=max(int(getattr(message, "id", 0) or 0) for message in messages), stored_count=CHANNEL_DB.get_sync(channel_id).get("stored_count", 0), backfill_complete=complete, last_sync_at=CHANNEL_DB.now(), last_error="")
                    if complete: break
                    cursor = oldest
            except Exception as exc:
                CHANNEL_DB.update_sync(channel_id, last_sync_at=CHANNEL_DB.now(), last_error=f"{type(exc).__name__}: {exc}"[:200])
    finally:
        try: await asyncio.wait_for(client.disconnect(), timeout=10)
        except Exception: pass
        await asyncio.to_thread(shutil.rmtree, work_dir, ignore_errors=True)


def ensure_channel_db_sync(channel_ids: list[str]) -> None:
    # 节流:原来每次打开/切页签都新起一轮 TG 同步(连 TG+逐条入库匹配),
    # 与列表查询抢 DB 锁。定时监控每 5 分钟一轮,手动"立即检查"走独立入口。
    global _channel_db_task, _channel_db_last_started
    now = time.monotonic()
    if (_channel_db_task is None or _channel_db_task.done()) and now - _channel_db_last_started >= 240:
        _channel_db_last_started = now
        _channel_db_task = asyncio.create_task(sync_channel_database(channel_ids))


async def backfill_tmdb_names() -> None:
    """Repair canonical names for all IDs needing repair, once per TMDB identity."""
    cache_rows = await asyncio.to_thread(CHANNEL_DB.list_tmdb_name_cache)
    cached = {(str(row["media_type"]), int(row["tmdb_id"])): row for row in cache_rows}
    repair_ids = set(await asyncio.to_thread(CHANNEL_DB.list_tmdb_ids_needing_backfill))
    all_ids = await asyncio.to_thread(CHANNEL_DB.list_tmdb_ids)

    # Cached canonical names cheaply repair rows which are not marked stale.
    for identity, row in cached.items():
        if identity not in repair_ids:
            await asyncio.to_thread(CHANNEL_DB.save_tmdb_name_cache, identity[0], identity[1], row["title"], row.get("year") or "")

    # Force-refresh stale IDs even when a cache row exists. This is one TMDB
    # detail request per distinct type/ID, then one bulk SQLite update per ID.
    for media_type, tmdb_id in all_ids:
        identity = (media_type, tmdb_id)
        if identity in cached and identity not in repair_ids:
            continue
        try:
            payload, _ = await tmdb_request(f"{media_type}/{tmdb_id}", {"language": "zh-CN"})
            title = str((payload.get("title") if media_type == "movie" else payload.get("name")) or "").strip()
            release = payload.get("release_date") if media_type == "movie" else payload.get("first_air_date")
            year = str(release or "")[:4]
            if title:
                await asyncio.to_thread(CHANNEL_DB.save_tmdb_name_cache, media_type, tmdb_id, title, year)
        except (HTTPException, KeyError, TypeError, ValueError):
            # Keep existing values when TMDB is unavailable or the item is gone.
            continue


def ensure_tmdb_name_backfill() -> None:
    global _tmdb_name_task, _tmdb_name_last_started
    now = time.monotonic()
    if (_tmdb_name_task is None or _tmdb_name_task.done()) and now - _tmdb_name_last_started >= 3600:
        _tmdb_name_last_started = now
        _tmdb_name_task = asyncio.create_task(backfill_tmdb_names())



async def get_tg_channel_info(channel_ids: list[str]) -> dict[str, dict[str, Any]]:
    """5 分钟内存缓存 + 锁防并发连接;失败降级返回 error 状态。"""
    key = tuple(channel_ids)
    now = time.monotonic()
    if _channel_cache["key"] == key and now - _channel_cache["at"] < _channel_cache["ttl"]:
        return _channel_cache["data"]
    async with _channel_lock:
        now = time.monotonic()
        if _channel_cache["key"] == key and now - _channel_cache["at"] < _channel_cache["ttl"]:
            return _channel_cache["data"]
        try:
            data = await fetch_tg_channels(channel_ids)
            ttl = CHANNEL_CACHE_TTL
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:200]
            logging.warning("TG 频道信息拉取失败,降级返回已有状态: %s", error)
            data = {
                channel: {"title": "", "username": "", "messages": [],
                          "messages_total": 0, "status": "error", "error": error}
                for channel in channel_ids
            }
            ttl = CHANNEL_ERROR_CACHE_TTL
        _channel_cache.update({"key": key, "at": time.monotonic(), "ttl": ttl, "data": data})
        return data


async def get_settings_data() -> dict[str, Any]:
    state = await asyncio.to_thread(read_phase1_state)
    stored = state.get("settings") if isinstance(state.get("settings"), dict) else {}
    stored = {key: value for key, value in stored.items() if key not in LEGACY_SETTING_KEYS}
    result = {**DEFAULT_SETTINGS, **stored}
    phase = state.get("preferences") if isinstance(state.get("preferences"), dict) else {}
    result["auto_transfer_enabled"] = bool(phase.get("auto_transfer_enabled", True))
    result["unlock_budget"] = int(phase.get("unlock_budget", 0) or 0)
    return {key: value for key, value in result.items() if key not in SENSITIVE_KEYS}


async def get_channels_data() -> dict[str, dict[str, Any]]:
    if MOCK_DATA:
        data = mock_channels()
        ensure_channel_db_sync(list(data.keys()))
        ensure_tmdb_name_backfill()
        return data
    raw = await read_json_file("channel_state.json", {})
    state: dict[str, dict[str, Any]] = {}
    if isinstance(raw, dict):
        nested = raw.get("channels") if isinstance(raw.get("channels"), dict) else raw
        state = {str(k): v for k, v in nested.items() if isinstance(v, dict)}
    # 监控频道以 settings monitor_channels 为准,读不到时用 channel_state keys 兜底
    try:
        channel_ids = parse_channel_list((await get_settings_data()).get("monitor_channels"))
    except Exception as exc:
        logging.warning("读取设置失败,频道列表用 channel_state 兜底: %s", exc)
        channel_ids = list(state.keys())
    if not channel_ids:
        return {}
    merged: dict[str, dict[str, Any]] = {}
    for channel in channel_ids:
        entry = dict(state.get(channel) or {})
        sync = CHANNEL_DB.get_sync(channel)
        # Prefer the entity metadata persisted during TG sync, then plugin state, then ID.
        entry["title"] = str(sync.get("title") or entry.get("title") or channel)
        entry["username"] = str(sync.get("username") or entry.get("username") or "")
        entry["messages"] = []
        entry["messages_total"] = int(sync.get("stored_count") or 0)
        entry.setdefault("status", "online" if entry.get("title") else "unknown")
        entry.setdefault("last_message_id", None)
        entry.setdefault("checked_at", None)
        merged[channel] = entry
    ensure_channel_db_sync(list(merged.keys()))
    ensure_tmdb_name_backfill()
    return merged


TASK_CENTER_STATUS_LABELS = {
    "downloading": "下载中", "pending_download": "排队中", "ready": "排队下载", "wait": "排队下载", "pause": "已暂停",
    "uploading": "上传中", "pending_upload": "排队上传", "failed": "失败", "error": "失败",
    "pending_reconciliation": "提交对账中",
}


def task_wait_info(item: dict[str, Any]) -> dict[str, str]:
    """Why a queued task has not started, in words the task page can show.

    An auto transfer first sits in the compare pool for five minutes so a
    better version of the same episode can still win. That wait used to be
    indistinguishable from a stuck scheduler: same 排队中 label, same
    等待下载槽位 caption, no start time. Name the stage and the moment it
    becomes due so a normal wait never reads as a hang again.
    """
    status = str(item.get("status") or "")
    stage = str(item.get("stage") or "")
    if status == "pending_download" and stage == "compare":
        created = parse_task_time(item.get("created_at"))
        wait_until = ""
        if created:
            try:
                wait_until = (datetime.fromisoformat(created) + timedelta(seconds=EPISODE_COMPARE_WINDOW_SECONDS)).isoformat()
            except (TypeError, ValueError, OverflowError):
                wait_until = ""
        return {"status_label": "待比较", "wait_reason": "同集多版本比较中", "wait_until": wait_until}
    if status == "pending_reconciliation":
        return {"status_label": "提交对账中", "wait_reason": "已提交 Gopeed，等待对账确认", "wait_until": ""}
    if status == "pending_download":
        return {"status_label": "排队中", "wait_reason": "等待下载槽位", "wait_until": ""}
    return {"status_label": TASK_CENTER_STATUS_LABELS.get(status, status), "wait_reason": "", "wait_until": ""}


def task_center_group(item: dict[str, Any]) -> str:
    status = queue_status(item)
    if status == "failed":
        return "failed"
    if status in {"uploading", "pending_upload"} or item.get("_kind") == "upload":
        return "upload"
    if status in {"downloading", "pending_download", "pending_reconciliation", "ready", "wait", "pause", "paused", "running"}:
        return "download"
    return ""


def task_center_identity(item: dict[str, Any]) -> str:
    try:
        tmdb_id = int(item.get("tmdb_id") or 0)
    except (TypeError, ValueError):
        tmdb_id = 0
    try:
        season = int(item.get("season") or item.get("season_number") or 0)
        episode = int(item.get("episode") or item.get("episode_number") or 0)
    except (TypeError, ValueError):
        season, episode = 0, 0
    if tmdb_id and (season or episode):
        return f"tmdb:{tmdb_id}:s{season}:e{episode}"
    filename = str(item.get("planned_name") or item.get("upload_name") or item.get("name") or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if filename:
        return "file:" + re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", filename).casefold(), flags=re.UNICODE)
    task_id = str(item.get("task_id") or item.get("id") or item.get("gopeed_task_id") or "").strip()
    return "id:" + task_id if task_id else "fallback:" + re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(item.get("title") or "未命名任务")).casefold(), flags=re.UNICODE)


def task_center_priority(item: dict[str, Any]) -> int:
    # 同一集有进行中任务时，旧失败任务不能遮蔽它；失败只在没有更新进展时展示。
    if queue_status(item) == "failed":
        return 1
    if item.get("_source") == "CD2":
        return 4
    if item.get("_source") in {"Gopeed", "视界"}:
        return 3
    return 2


async def get_cd2_task_center_items() -> list[dict[str, Any]]:
    token = await asyncio.to_thread(cd2_client.read_token, CD2_TOKEN_FILE)
    if not token:
        return []
    try:
        raw_tasks = await measured_cd2_uploads(token)
    except (grpc.RpcError, OSError, ValueError) as exc:
        logging.warning("task center CD2 poll failed (%s)", type(exc).__name__)
        return []
    items: list[dict[str, Any]] = []
    for raw in raw_tasks:
        if not isinstance(raw, dict):
            continue
        raw_status = str(raw.get("status") or "").casefold()
        if raw_status in {"done", "completed", "success", "finished"}:
            status = "done"
        elif raw_status in {"failed", "error", "fail"}:
            status = "failed"
        elif raw_status in {"pending", "queued", "waiting"}:
            status = "pending_upload"
        else:
            status = "uploading"
        items.append({
            **raw, "id": raw.get("id") or raw.get("task_id") or raw.get("name"),
            "name": raw.get("name") or raw.get("upload_name") or "未命名上传",
            "planned_name": raw.get("name") or raw.get("upload_name") or "未命名上传",
            "title": raw.get("title") or raw.get("series_name") or raw.get("name") or "未命名上传",
            "size": raw.get("size") or raw.get("total_size") or 0,
            "total_size": raw.get("size") or raw.get("total_size") or 0,
            "transferred": raw.get("transferred") or raw.get("uploaded") or 0,
            "downloaded": raw.get("transferred") or raw.get("uploaded") or 0,
            "speed": raw.get("speed") or 0,
            "status": status, "_kind": "upload", "_source": "CD2",
        })
    return items


async def get_task_center_media_metadata(item: dict[str, Any], image_base: str = "https://image.tmdb.org/t/p") -> dict[str, Any]:
    try:
        tmdb_id = int(item.get("tmdb_id") or 0)
    except (TypeError, ValueError):
        tmdb_id = 0
    media_type = str(item.get("media_type") or ("tv" if item.get("season") or item.get("episode") else "movie"))
    if tmdb_id <= 0 or media_type not in {"tv", "movie"}:
        return {}
    matched = await canonical_match_for_existing({"tmdb_id": tmdb_id, "media_type": media_type, "poster_url": item.get("poster_url") or ""}, image_base)
    if matched and not matched.get("poster_url"):
        try:
            payload, resolved_image_base = await tmdb_request(f"{media_type}/{tmdb_id}", {"language": "zh-CN"})
            poster = tmdb_image_url(payload.get("poster_path"), resolved_image_base or image_base)
            if poster:
                matched = {**matched, "poster_url": poster}
        except (HTTPException, TypeError, ValueError):
            pass
    return matched or {}


def normalize_gopeed_task(item: dict[str, Any], known: dict[str, Any] | None = None) -> dict[str, Any]:
    raw_status = str(item.get("status") or "").casefold()
    status = {"running": "downloading", "ready": "pending_download", "wait": "pending_download", "pause": "pause", "error": "failed", "done": "done"}.get(raw_status, raw_status or "pending_download")
    meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
    opts = meta.get("opts") if isinstance(meta.get("opts"), dict) else {}
    res = meta.get("res") if isinstance(meta.get("res"), dict) else {}
    progress, speed = gopeed_progress(item)
    name = str(opts.get("name") or item.get("name") or "")
    result = {
        **dict(known or {}), **item,
        "id": str(item.get("id") or item.get("taskId") or ""),
        "gopeed_task_id": str(item.get("id") or item.get("taskId") or ""),
        "name": name or (known or {}).get("name") or "未命名下载",
        "planned_name": name or (known or {}).get("planned_name") or "",
        "size": int(res.get("size") or item.get("size") or (known or {}).get("size") or 0),
        "total_size": int(res.get("size") or item.get("size") or (known or {}).get("size") or 0),
        "downloaded": progress if progress is not None else int((known or {}).get("downloaded") or 0),
        "speed": speed if speed is not None else 0,
        "status": status,
        "error": item.get("errorMessage") or item.get("error") or (known or {}).get("error") or "",
        "_kind": "download", "_source": (known or {}).get("_source") or "Gopeed",
    }
    return result


async def get_owned_task_center_items() -> list[dict[str, Any]]:
    rows = await asyncio.to_thread(CHANNEL_DB.list_media_tasks, 2000)
    items: list[dict[str, Any]] = []
    for row in rows:
        item = {key: value for key, value in row.items() if key != "gopeed_req"}
        item.update({
            "id": row.get("task_id"), "task_id": row.get("task_id"),
            "name": row.get("planned_name") or row.get("title"),
            "_kind": "upload" if row.get("stage") in {"upload", "cd2_copy"} or row.get("status") in {"pending_upload", "uploading"} else "download",
            "_source": "视界",
        })
        items.append(item)
    for confirmation in await asyncio.to_thread(CHANNEL_DB.list_match_confirmations, 500):
        items.append({
            **confirmation,
            "id": f"match:{confirmation.get('channel_id')}:{confirmation.get('message_id')}",
            "task_id": f"match:{confirmation.get('channel_id')}:{confirmation.get('message_id')}",
            "title": str(confirmation.get("title") or "待确认匹配"),
            "name": str(confirmation.get("title") or "待确认匹配"),
            "planned_name": str(confirmation.get("title") or "待确认匹配"),
            "status": "waiting", "_kind": "download", "_source": "频道匹配",
            "_task_type": "match_confirmation", "candidate_items": confirmation.get("match_candidates") or [],
        })
    return items


async def get_task_center_items() -> list[dict[str, Any]]:
    combined = await get_owned_task_center_items()
    if GOPEED_TOKEN:
        try:
            gopeed_tasks = list((await _current_gopeed_tasks()).values())
            by_id = {str(item.get("gopeed_task_id") or ""): item for item in combined if item.get("gopeed_task_id")}
            by_name = {normalize_subscription_title(str(item.get("planned_name") or item.get("name") or "")): item for item in combined if item.get("planned_name") or item.get("name")}
            for task in gopeed_tasks:
                task_id = str(task.get("id") or task.get("taskId") or "")
                meta = task.get("meta") if isinstance(task.get("meta"), dict) else {}
                opts = meta.get("opts") if isinstance(meta.get("opts"), dict) else {}
                name = str(opts.get("name") or task.get("name") or "")
                known = by_id.get(task_id) or by_name.get(normalize_subscription_title(name))
                combined.append(normalize_gopeed_task(task, known))
        except HTTPException as exc:
            logging.warning("task center Gopeed query failed (%s)", type(exc).__name__)
    cd2_items = await get_cd2_task_center_items()
    # CD2 progress entries identify files by their mounted filename, while the
    # Horizon row carries the TMDB episode identity. Join by normalized planned
    # filename so the live CD2 counters replace the pending Horizon counters.
    owned_by_filename = {
        normalize_subscription_title(str(item.get("planned_name") or item.get("name") or "")): item
        for item in combined
        if item.get("_source") == "视界" and (item.get("planned_name") or item.get("name"))
    }
    for item in cd2_items:
        filename_key = normalize_subscription_title(str(item.get("planned_name") or item.get("name") or ""))
        known = owned_by_filename.get(filename_key) if filename_key else None
        if known:
            item = {**known, **item}
            # Owned row's downloaded=size is local copy progress; CD2 transferred is real upload progress.
            item["downloaded"] = item.get("transferred") or 0
            item["speed"] = item.get("speed") or 0
            item["_kind"] = "upload"
            item["_source"] = "CD2"
        combined.append(item)
    by_key: dict[str, dict[str, Any]] = {}
    done_keys = {task_center_identity(raw) for raw in combined if queue_status(raw) == "done"}
    for raw in combined:
        status = queue_status(raw)
        if status == "done":
            continue
        # 同一集已经有版本成功入库，旧失败任务不再展示。
        if status == "failed" and task_center_identity(raw) in done_keys:
            continue
        group = task_center_group(raw)
        if not group:
            continue
        item = {**raw, "status": status, "_task_group": group}
        if group == "upload" and item.get("_source") != "CD2":
            item["downloaded"] = item.get("transferred") or 0
            item["speed"] = 0
        key = task_center_identity(item)
        previous = by_key.get(key)
        if not previous or task_center_priority(item) > task_center_priority(previous):
            by_key[key] = item
    return sorted(by_key.values(), key=lambda item: str(item.get("task_time") or item.get("created_at") or ""), reverse=True)


@app.get("/api/tasks")
async def task_center(request: Request, group: str = "download", page: int = 1, page_size: int = 10):
    require_auth(request)
    if group not in {"download", "upload", "failed"}:
        raise HTTPException(status_code=400, detail="任务组只能是 download、upload 或 failed")
    page_size = min(10, max(1, int(page_size or 10)))
    page = max(1, int(page or 1))
    active_items = await get_task_center_items()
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
                metadata_cache[cache_key] = await get_task_center_media_metadata(item)
            except (HTTPException, TypeError, ValueError):
                metadata_cache[cache_key] = {}
        metadata = metadata_cache.get(cache_key, {})
        item["title"] = metadata.get("title") or item.get("title") or item.get("series_name") or item.get("planned_name") or item.get("name") or "未命名任务"
        item["year"] = metadata.get("year") or item.get("year") or ""
        item["poster_url"] = metadata.get("poster_url") or item.get("poster_url") or ""
        item["media_type"] = metadata.get("media_type") or media_type
        if item["media_type"] == "tv" and tmdb_id > 0 and cache_key not in missing_cache:
            try:
                missing = await get_emby_missing_data("tv", tmdb_id)
                missing_cache[cache_key] = int(missing.get("count") or 0) if missing.get("configured") and not missing.get("error") else None
            except (HTTPException, TypeError, ValueError):
                missing_cache[cache_key] = None
        missing_count = missing_cache.get(cache_key)
        if missing_count is not None:
            item["missing_count"] = missing_count
        item.update(task_wait_info(item))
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
            "status": items[0].get("status"), **task_wait_info(items[0]),
            "count": len(items),
            "episode_min": min(episodes) if episodes else None,
            "episode_max": max(episodes) if episodes else None,
            "total_size": sum(int(x.get("total_size") or x.get("size") or 0) for x in items),
            "items": [{**{field: x.get(field) for field in compact_fields},
                       **task_wait_info(x)} for x in items],
        })
    summary = {
        "download_speed": sum(int(x.get("speed") or 0) for x in active_items if str(x.get("status")) == "downloading"),
        # CD2's own globalBytesPerSecond is the real upload speed; per-task
        # speeds are derived from transferredBytes deltas and only sum to
        # roughly this. Fall back to the sum if CD2 reported no global.
        "upload_speed": int(cd2_client.last_global_speed()) or sum(int(x.get("speed") or 0) for x in active_items if str(x.get("status")) == "uploading"),
        "downloading": sum(1 for x in active_items if str(x.get("status")) == "downloading"),
        "uploading": sum(1 for x in active_items if str(x.get("status")) == "uploading"),
    }
    try:
        usage = shutil.disk_usage(DOWNLOADS_DIR)
        summary["disk_free"] = usage.free
        summary["disk_total"] = usage.total
    except OSError:
        pass
    return {"group": group, "page": page, "page_size": page_size, "total": total, "units_total": len(units), "pages": pages, "counts": counts, "summary": summary, "items": result}

def safe_gopeed_local_file(task: dict[str, Any], local_row: dict[str, Any] | None = None) -> Path | None:
    local = dict(local_row or {})
    planned = str(local.get("planned_name") or task.get("name") or "").strip()
    local.setdefault("planned_name", planned)
    local.setdefault("title", planned)
    located = locate_gopeed_download(task, local)
    if located:
        try:
            located.resolve(strict=True).relative_to(DOWNLOADS_DIR.resolve())
            return located
        except (OSError, ValueError):
            return None
    raw = str(local.get("download_path") or "")
    if raw:
        try:
            path = Path(raw).resolve(strict=True)
            path.relative_to(DOWNLOADS_DIR.resolve())
            if path.is_file():
                return path
        except (OSError, ValueError):
            return None
    return None


def parse_gopeed_snapshot(payload: Any) -> dict[str, dict[str, Any]]:
    """Accept complete task lists only. Never silently drop malformed rows."""
    totals = []
    while isinstance(payload, dict):
        if (str(payload.get("code", 0)) != "0" or payload.get("success") is False
                or payload.get("error") or payload.get("hasMore") or payload.get("has_more")
                or payload.get("next") or payload.get("nextCursor") or payload.get("partial")
                or payload.get("complete") is False or payload.get("offset", 0) not in (0, "0")):
            raise ValueError("unsuccessful or incomplete Gopeed listing")
        for field in ("total", "totalCount", "total_count"):
            if field in payload:
                totals.append(str(payload[field]))
        containers = [payload[key] for key in ("tasks", "data", "list") if key in payload]
        if len(containers) != 1:
            raise ValueError("ambiguous Gopeed listing")
        payload = containers[0]
    if not isinstance(payload, list) or any(total != str(len(payload)) for total in totals):
        raise ValueError("missing or partial Gopeed task list")
    tasks = {}
    for item in payload:
        if not isinstance(item, dict):
            raise ValueError("invalid Gopeed task")
        key = item.get("id") or item.get("taskId")
        if type(key) not in (str, int) or not str(key).strip() or str(key) in tasks:
            raise ValueError("invalid or duplicate Gopeed task ID")
        tasks[str(key)] = item
    return tasks


async def _current_gopeed_tasks(timeout: float = 10) -> dict[str, dict[str, Any]]:
    try:
        with DEPENDENCIES["gopeed_tasks"].measure():
            payload = await gopeed_request("GET", "/api/v1/tasks", timeout=timeout)
            return parse_gopeed_snapshot(payload)
    except (ValueError, TypeError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=503, detail="Gopeed 任务列表不完整，暂缓对账") from exc


async def _delete_gopeed_task(task_id: str, task: dict[str, Any] | None, local_row: dict[str, Any] | None) -> None:
    if task is not None:
        await gopeed_request("DELETE", f"/api/v1/tasks/{urllib.parse.quote(task_id, safe='')}?force=false", timeout=15)
    local_file = safe_gopeed_local_file(task or {}, local_row)
    if local_file:
        await asyncio.to_thread(local_file.unlink)
        await asyncio.to_thread(remove_empty_legacy_task_dir, local_file)
    if local_row and local_row.get("task_id"):
        await asyncio.to_thread(CHANNEL_DB.delete_media_task, str(local_row["task_id"]))


async def _task_action_gopeed_map() -> dict[str, dict[str, Any]]:
    return await _current_gopeed_tasks()


@app.post("/api/task-actions")
async def task_actions(request: Request):
    require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="任务操作格式不正确")
    action = str(body.get("action") or "")
    ids = list(dict.fromkeys(str(value).strip() for value in body.get("ids", []) if str(value).strip())) if isinstance(body.get("ids"), list) else []
    if action in {"delete", "clear_failed"} and body.get("confirmed") is not True:
        raise HTTPException(status_code=400, detail="删除操作需要确认")
    tasks = await _task_action_gopeed_map()
    local_rows = await asyncio.to_thread(CHANNEL_DB.list_media_tasks, 2000)
    local_by_id = {str(row.get("task_id")): row for row in local_rows}
    local_by_gopeed = {str(row.get("gopeed_task_id")): row for row in local_rows if row.get("gopeed_task_id")}
    if action in {"pause_all", "continue_all"}:
        verb = "pause" if action == "pause_all" else "continue"
        statuses = {"running", "ready", "wait"} if action == "pause_all" else {"pause"}
        selected = [task_id for task_id, task in tasks.items() if str(task.get("status") or "").casefold() in statuses]
        failures = []
        for task_id in selected:
            try:
                await gopeed_request("PUT", f"/api/v1/tasks/{urllib.parse.quote(task_id, safe='')}/{verb}", timeout=15)
            except HTTPException as exc:
                failures.append({"id": task_id, "error": exc.detail})
        return {"ok": not failures, "action": action, "affected": len(selected) - len(failures), "failures": failures}
    if action == "clear_failed":
        failed_ids = [task_id for task_id, task in tasks.items() if str(task.get("status") or "").casefold() == "error"]
        failures = []
        affected = 0
        for task_id in failed_ids:
            try:
                await _delete_gopeed_task(task_id, tasks[task_id], local_by_gopeed.get(task_id))
                affected += 1
            except (HTTPException, OSError) as exc:
                failures.append({"id": task_id, "error": getattr(exc, "detail", str(exc))})
        rows_with_gopeed = {str(row.get("task_id")) for row in local_by_gopeed.values()}
        for row in local_rows:
            local_id = str(row.get("task_id") or "")
            if row.get("status") != "failed" or local_id in rows_with_gopeed:
                continue
            try:
                await _delete_gopeed_task(str(row.get("gopeed_task_id") or ""), None, row)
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
                await gopeed_request("PUT", f"/api/v1/tasks/{urllib.parse.quote(gopeed_id, safe='')}/{verb}", timeout=15)
                if row:
                    await asyncio.to_thread(CHANNEL_DB.update_media_task, str(row["task_id"]), status="downloading" if action == "continue" else "paused", error="")
            elif action == "delete":
                if row and str(row.get("stage") or "") == "cd2_copy":
                    states = await get_115_upload_states()
                    if states.get(str(row.get("planned_name") or "")) == "uploading":
                        raise HTTPException(status_code=409, detail="115 仍在上传该文件，暂不能删除")
                await _delete_gopeed_task(gopeed_id, task, row)
            elif row and str(row.get("stage") or "") in {"upload", "cd2_copy", "upload_recovery"}:
                path = safe_gopeed_local_file({}, row)
                if not path:
                    raise HTTPException(status_code=409, detail="找不到可重试的本地上传文件")
                # A retry requests reconciliation first. The worker must confirm
                # CD2 is readable and has no active upload before preserving a target.
                await asyncio.to_thread(CHANNEL_DB.update_media_task, str(row["task_id"]), status="pending_upload", stage="upload_recovery", error="已请求上传恢复，等待后台核查 CD2 与 115")
            elif task is not None:
                await gopeed_request("PUT", f"/api/v1/tasks/{urllib.parse.quote(gopeed_id, safe='')}/continue", timeout=15)
                if row:
                    await asyncio.to_thread(CHANNEL_DB.update_media_task, str(row["task_id"]), status="downloading", stage="download", error="")
            elif row and row.get("stage") == "submit" and row.get("status") == "pending_reconciliation":
                raise HTTPException(status_code=409, detail="Gopeed 提交结果待对账，未重建任务")
            elif row and str(row.get("gopeed_req") or ""):
                await asyncio.to_thread(reset_media_task_for_redownload, str(row["task_id"]))
                await start_pending_episode_downloads()
            else:
                raise HTTPException(status_code=404, detail="找不到可重试的任务或源文件")
            completed.append(requested_id)
        except (HTTPException, OSError) as exc:
            failures.append({"id": requested_id, "error": getattr(exc, "detail", str(exc))})
    return {"ok": not failures, "action": action, "affected": len(completed), "failures": failures}


@app.get("/api/queues")
async def queues(request: Request):
    require_auth(request)
    return await get_queues_data()


@app.get("/api/pending")
async def pending(request: Request):
    require_auth(request)
    return list(MOCK_PENDING) if MOCK_DATA else []


@app.get("/api/channels")
async def channels(request: Request):
    require_auth(request)
    return await get_channels_data()


SENSITIVE_KEYS = {"quark_bot_token", "gopeed_token", "ai_api_key", "cd2_api_token"}
_SETTINGS_LOCK = asyncio.Lock()
_MANUAL_INBOX_LOCK = asyncio.Lock()


async def reconcile_gopeed_submissions() -> int:
    pending = await asyncio.to_thread(CHANNEL_DB.list_pending_submissions)
    if not pending:
        return 0
    try:
        tasks = list((await _current_gopeed_tasks()).values())
    except (HTTPException, ValueError, TypeError) as exc:
        logging.info("Gopeed task list unavailable, retaining pending submissions (%s)", type(exc).__name__)
        return 0
    reconciled = 0
    for row in pending:
        matches = [task for task in tasks if gopeed_reconciliation_matches(task, str(row.get("task_id") or ""), str(row.get("planned_name") or ""))]
        if not matches and gopeed_submit_is_stale(row):
            changes = {"status": "failed", "stage": "download",
                       "error": "Gopeed 未找到这次提交，已释放下载槽位，可重试或重新转存"}
        elif len(matches) == 1:
            remote_id = matches[0].get("id") or matches[0].get("taskId")
            changes = {"status": "downloading", "stage": "download",
                       "gopeed_task_id": str(remote_id), "error": ""}
        else:
            continue
        try:
            changed = await asyncio.to_thread(
                CHANNEL_DB.update_media_task, str(row["task_id"]),
                expected_updated_at=row["updated_at"], **changes,
            )
            if changed:
                reconciled += 1
        except (OSError, sqlite3.Error) as exc:
            logging.warning("Gopeed 对账写入失败 task=%s error=%s", row.get("task_id"), type(exc).__name__)
    return reconciled


async def reconcile_pending_submissions() -> None:
    try:
        await reconcile_gopeed_submissions()
    except (OSError, sqlite3.Error) as exc:
        logging.warning("Gopeed pending submission scan failed (%s)", type(exc).__name__)


def normalize_subscription_title(value: str) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"[\W_]+", "", value, flags=re.UNICODE)



def auto_transfer_enabled(state: dict[str, Any] | None = None) -> bool:
    state = state or read_phase1_state()
    return bool(state.get("preferences", {}).get("auto_transfer_enabled", True))


@app.get("/api/settings")
async def settings(request: Request):
    require_auth(request)
    current = await get_settings_data()
    public = {key: value for key, value in current.items() if key not in SENSITIVE_KEYS and key not in LEGACY_SETTING_KEYS}
    phase_state = await asyncio.to_thread(read_phase1_state)
    public["unlock_budget"] = int(phase_state.get("preferences", {}).get("unlock_budget", 0) or 0)
    public["auto_transfer_enabled"] = auto_transfer_enabled(phase_state)
    public["ai_api_key_configured"] = bool(str((phase_state.get("settings") or {}).get("ai_api_key") or "").strip())
    public["ai_api_key"] = ""
    return public


@app.put("/api/settings")
async def update_settings(request: Request):
    require_auth(request)
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="设置内容格式不正确")
    for key in LEGACY_SETTING_KEYS:
        payload.pop(key, None)
    async with _SETTINGS_LOCK:
        current = await get_settings_data()
        try:
            channel_ai.validate({**channel_ai.DEFAULTS, **current, **payload})
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        state = await asyncio.to_thread(read_phase1_state)
        app_settings = {
            "unlock_budget": max(0, int(payload.pop("unlock_budget", current.get("unlock_budget", 0)) or 0)),
            "auto_transfer_enabled": bool(payload.pop("auto_transfer_enabled", current.get("auto_transfer_enabled", True))),
        }
        local_payload = {key: value for key, value in payload.items() if key in DEFAULT_SETTINGS and key not in SENSITIVE_KEYS}
        existing_ai_key = str((state.get("settings") or {}).get("ai_api_key") or "")
        submitted_ai_key = str(payload.get("ai_api_key") or "").strip()
        local_payload["ai_api_key"] = submitted_ai_key or existing_ai_key
        state["settings"] = {key: value for key, value in {**current, **local_payload}.items() if key not in LEGACY_SETTING_KEYS}
        state.setdefault("preferences", {}).update(app_settings)
        await asyncio.to_thread(write_phase1_state, state)
        result = {**state["settings"], **app_settings}
        public_result = {key: value for key, value in result.items() if key not in SENSITIVE_KEYS}
        public_result["ai_api_key"] = ""
        public_result["ai_api_key_configured"] = bool(str((state.get("settings") or {}).get("ai_api_key") or "").strip())
        wake_ai_queue()
        return public_result


def re0_authorized(payload: Any) -> bool:
    if isinstance(payload, dict):
        for key in ("authorized", "is_authorized", "logged_in", "connected", "authenticated"):
            value = payload.get(key)
            if isinstance(value, bool):
                return value
        for key in ("status", "account", "user", "data", "result"):
            if key in payload:
                value = payload[key]
                if isinstance(value, str) and key == "status":
                    return value.casefold() in {"authorized", "connected", "ok", "success", "logged_in"}
                if isinstance(value, (dict, list)):
                    return re0_authorized(value)
    if isinstance(payload, list):
        return any(re0_authorized(value) for value in payload)
    return False


def re0_resource_rows(payload: Any) -> list[dict[str, Any]]:
    """Normalize common resource response envelopes while retaining provider fields."""
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("items", "resources", "results", "candidates", "data", "list"):
        value = payload.get(key)
        if isinstance(value, list):
            rows = [row for row in value if isinstance(row, dict)]
            if rows:
                return rows
        if isinstance(value, dict):
            rows = re0_resource_rows(value)
            if rows:
                return rows
    return []


def normalize_re0_resource(item: dict[str, Any]) -> dict[str, Any]:
    base_title = str(item.get("title") or item.get("name") or item.get("file_name") or item.get("resource_name") or "未命名资源")
    remark = str(item.get("remark") or item.get("message_text") or "").strip()
    title = remark or base_title
    raw_points = item.get("unlock_points", item.get("points", item.get("cost_points", item.get("required_points", item.get("price_points")))))
    try:
        points = max(0, int(raw_points)) if raw_points is not None else None
    except (TypeError, ValueError):
        points = None
    unlocked = any(
        item.get(key) is True or str(item.get(key) or "").strip().casefold() in {"1", "true", "yes", "unlocked", "free"}
        for key in ("unlocked", "is_unlocked", "already_unlocked", "free", "is_free")
    )
    if points == 0:
        unlocked = True
    episode = item.get("episode") if isinstance(item.get("episode"), dict) else {}
    episode_range = item.get("episode_range") or item.get("episodes") or item.get("episode_text") or item.get("episode_label") or episode.get("source_text") or ""
    raw_size = item.get("size") or item.get("total_size") or item.get("file_size") or 0
    if isinstance(raw_size, str):
        match = re.fullmatch(r"\s*([0-9.]+)\s*([KMGT]?B?|G|M|K)?\s*", raw_size, re.I)
        if match:
            factor = {"": 1, "B": 1, "K": 1024, "KB": 1024, "M": 1024**2, "MB": 1024**2, "G": 1024**3, "GB": 1024**3, "T": 1024**4, "TB": 1024**4}.get((match.group(2) or "").upper(), 1)
            size = int(float(match.group(1)) * factor)
        else:
            size = 0
    else:
        size = raw_size
    return {
        **item,
        "id": str(item.get("candidate_item_id") or item.get("id") or item.get("item_id") or item.get("item_key") or item.get("slug") or item.get("share_url") or title),
        "source": "re0",
        "provider": "夸克" if str(item.get("pan_type") or "").strip() in {"quark", "夸克", "夸克网盘"} else "115",
        "title": title,
        "episode_range": episode_range,
        "size": size,
        "points": points,
        "unlocked": unlocked,
        "date": item.get("published_at") or item.get("date") or "",
        "share_url": item.get("share_url") or item.get("url") or item.get("share_link") or "",
        "slug": item.get("slug") or "",
        "page_url": f"https://re0.me/resource/{item.get('slug')}" if item.get("slug") else "",
        "candidate_item_id": item.get("candidate_item_id") or item.get("item_id") or item.get("id"),
    }

def hdhaven_login_error(result: dict[str, Any]) -> str:
    """登录失败说人话；502 会被隧道换成通用错误页，调用方改用 422/409。"""
    if result.get("pending"):
        return "hdhaven 登录验证超时，还在后台处理，等一会儿再点，或改填 Cookie"
    error = str(result.get("error") or "")
    if "session limit" in error:
        return "hdhaven 登录浏览器会话被占用，等几分钟再试，或改填 Cookie"
    if "600010" in error or "人机验证" in error:
        return "hdhaven 人机验证没通过，改填 Cookie 登录"
    return error or "hdhaven 登录验证失败，请改用 Cookie 登录"


async def channel_params(site: str = "", force_hdhaven: bool = False) -> dict[str, Any]:
    """视界自己的渠道凭据；只有 hdhaven 搜索/转存才经内嵌浏览器换 Cookie，
    不能让 hdhaven 登录失败连带 dian115 搜索一起报错。"""
    params = await asyncio.to_thread(site_channels.load_credentials, CREDENTIALS_FILE)
    if site == "gying" and not str(params.get("gying_cookie") or "").strip():
        username = str(params.get("gying_username") or "").strip()
        password = str(params.get("gying_password") or "")
        if username and password:
            from core.channels import gying as gying_mod
            cookie = await asyncio.to_thread(gying_mod.login, username, password)
            params["gying_cookie"] = cookie
            await asyncio.to_thread(site_channels.save_credentials, CREDENTIALS_FILE, {"gying_cookie": cookie})
    if site == "hdhaven" and (force_hdhaven or not str(params.get("hdhaven_cookie") or "").strip()):
        username = str(params.get("hdhaven_username") or "").strip()
        password = str(params.get("hdhaven_password") or "")
        if username and password:
            result = await hdhaven_login.get_cookie(
                username, password, force=force_hdhaven, wait_seconds=45,
                solver_url=str(params.get("hdhaven_turnstile_solver_url") or ""),
                solver_key=str(params.get("hdhaven_turnstile_solver_key") or ""),
            )
            if result.get("ok") and result.get("cookie"):
                params["hdhaven_cookie"] = result["cookie"]
                # 回写落盘，重启后不用重新过人机验证。
                await asyncio.to_thread(site_channels.save_credentials, CREDENTIALS_FILE, {"hdhaven_cookie": result["cookie"]})
            elif result.get("pending"):
                raise HTTPException(status_code=409, detail=hdhaven_login_error(result))
            else:
                raise HTTPException(status_code=422, detail=hdhaven_login_error(result))
    return params


async def receive_to_115(share_url: str, password: str = "", *, title: str = "",
                         tmdb_id: int = 0, media_type: str = "", year: str = "") -> dict[str, Any]:
    env = await read_horizon_env()
    cookie = str(env.get("ENV_115_COOKIES") or "").strip()
    headers = {"Cookie": cookie, "User-Agent": "Mozilla/5.0", "Referer": "https://115.com/"}
    async with httpx.AsyncClient(timeout=20, headers=headers) as client:
        folder_id = await resolve_115_upload_folder_id(env, client)
    rename_file = None
    if title and tmdb_id > 0:
        season_hint = parse_title_season(title)

        def rename_file(name: str, folder_path: str) -> str:
            # Same basic rename as the Quark download path: 剧名 (年份)
            # {tmdb-id} SxxExx, so TTD can organise it. Non-video files
            # and unparseable episodes keep their original names.
            if Path(name).suffix.lower() not in VIDEO_SUFFIXES:
                return ""
            season, episode = parse_resolved_episode_file(
                {"name": name, "path": folder_path}, season_hint)
            if media_type == "tv" and episode <= 0:
                return ""
            return format_media_filename(
                title, year, tmdb_id,
                season if media_type == "tv" else 0,
                episode if media_type == "tv" else 0,
                Path(name).suffix)
    wrap_folder_name = ""
    if rename_file is not None:
        safe_title = re.sub(r'[<>:\"/\\\\|?*\\x00-\\x1f]+', " ", title)
        safe_title = re.sub(r"\\s+", " ", safe_title).strip(" .")
        wrap_folder_name = f"{safe_title} ({year}) {{tmdb-{tmdb_id}}}" if year else f"{safe_title} {{tmdb-{tmdb_id}}}"
    return await asyncio.to_thread(
        site_channels.receive_115_share, cookie, share_url, password, folder_id,
        rename_file=rename_file, wrap_folder_name=wrap_folder_name,
    )


@app.get("/api/channels/credentials")
async def get_channel_credentials(request: Request):
    require_auth(request)
    return await asyncio.to_thread(site_channels.masked_credentials, CREDENTIALS_FILE)


@app.put("/api/channels/credentials")
async def put_channel_credentials(request: Request):
    require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="凭据格式不正确")
    await asyncio.to_thread(site_channels.save_credentials, CREDENTIALS_FILE, body)
    return await asyncio.to_thread(site_channels.masked_credentials, CREDENTIALS_FILE)


@app.post("/api/channels/{site}/login")
async def channel_login(site: str, request: Request):
    require_auth(request)
    if site not in site_channels.CHANNEL_KEYS:
        raise HTTPException(status_code=404, detail="未知渠道")
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="登录内容格式不正确")
    updates = {k: body[k] for k in site_channels.CHANNEL_KEYS[site] if k in body}
    await asyncio.to_thread(site_channels.save_credentials, CREDENTIALS_FILE, updates)
    params = await asyncio.to_thread(site_channels.load_credentials, CREDENTIALS_FILE)
    if site == "hdhaven" and (
        not str(params.get("hdhaven_cookie") or "").strip()
        or any(str(body.get(key) or "").strip() for key in (
            "hdhaven_username", "hdhaven_password", "hdhaven_turnstile_solver_url", "hdhaven_turnstile_solver_key"
        ))
    ):
        params = await channel_params("hdhaven", force_hdhaven=bool(str(params.get("hdhaven_cookie") or "").strip()))
        if not str(params.get("hdhaven_cookie") or "").strip():
            raise HTTPException(status_code=422, detail="hdhaven 没有可用会话")
        await asyncio.to_thread(site_channels.save_credentials, CREDENTIALS_FILE, {"hdhaven_cookie": params["hdhaven_cookie"]})
    if site == "gying" and str(body.get("gying_password") or "").strip():
        from core.channels import gying as gying_mod
        try:
            cookie = await asyncio.to_thread(
                gying_mod.login,
                str(params.get("gying_username") or "").strip(),
                str(params.get("gying_password") or ""),
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await asyncio.to_thread(site_channels.save_credentials, CREDENTIALS_FILE, {"gying_cookie": cookie})
        params = await asyncio.to_thread(site_channels.load_credentials, CREDENTIALS_FILE)
    re0_info = None
    if site == "re0" and (str(body.get("re0_password") or "").strip() or not site_channels.re0_configured(params)):
        username = str(params.get("re0_username") or "").strip()
        password = str(params.get("re0_password") or "")
        if username and password:
            try:
                cookie, re0_info = await asyncio.to_thread(re0_login.login_and_verify, username, password)
            except RuntimeError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            await asyncio.to_thread(site_channels.save_credentials, CREDENTIALS_FILE, {"re0_cookie": cookie})
            params = await asyncio.to_thread(site_channels.load_credentials, CREDENTIALS_FILE)
    if re0_info is not None:
        await asyncio.to_thread(site_channels.save_credentials, CREDENTIALS_FILE, {f"{site}_enabled": True})
        return {"ok": True, "site": site, **re0_info}
    try:
        info = await asyncio.to_thread(site_channels.verify_channel, site, params)
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await asyncio.to_thread(site_channels.save_credentials, CREDENTIALS_FILE, {f"{site}_enabled": True})
    return {"ok": True, "site": site, **info}


@app.delete("/api/channels/{site}/login")
async def channel_logout(site: str, request: Request):
    require_auth(request)
    if site not in site_channels.CHANNEL_KEYS:
        raise HTTPException(status_code=404, detail="未知渠道")
    await asyncio.to_thread(site_channels.save_credentials, CREDENTIALS_FILE, {k: None for k in site_channels.CHANNEL_KEYS[site]})
    return {"ok": True, "site": site}


@app.put("/api/channels/{site}/enabled")
async def channel_set_enabled(site: str, request: Request):
    require_auth(request)
    if site not in site_channels.CHANNEL_KEYS:
        raise HTTPException(status_code=404, detail="未知渠道")
    body = await request.json()
    if not isinstance(body, dict) or not isinstance(body.get("enabled"), bool):
        raise HTTPException(status_code=400, detail="enabled 必须是布尔值")
    await asyncio.to_thread(site_channels.save_credentials, CREDENTIALS_FILE, {f"{site}_enabled": body["enabled"]})
    return {"ok": True, "site": site, "enabled": body["enabled"]}


@app.get("/api/channels/status")
async def channels_status(request: Request):
    """三渠道个人信息与积分；单渠道失败只报该行，不连带其它渠道，
    也不在打开设置时触发 hdhaven 浏览器登录。"""
    require_auth(request)
    params = await asyncio.to_thread(site_channels.load_credentials, CREDENTIALS_FILE)

    async def one(site: str) -> dict[str, Any]:
        configured = {
            "re0": site_channels.re0_configured(params),
            "dian115": bool(str(params.get("dian115_email") or "").strip()
                            or str(params.get("dian115_cookie") or "").strip()),
            "hdhaven": bool(str(params.get("hdhaven_cookie") or "").strip()
                            or str(params.get("hdhaven_username") or "").strip()),
            "gying": bool(str(params.get("gying_cookie") or "").strip() or str(params.get("gying_username") or "").strip()),
        }[site]
        if not site_channels.channel_enabled(params, site):
            return {"logged": False, "enabled": False, "configured": configured}
        if not configured:
            return {"logged": False, "enabled": True}
        try:
            site_params = params
            if site == "gying":
                site_params = await channel_params("gying")
            profile = await asyncio.to_thread(site_channels.channel_profile, site, site_params)
            return {"logged": True, "enabled": True, **profile}
        except Exception as exc:  # 单渠道失败不拖垮整页
            return {"logged": False, "enabled": True, "configured": True, "error": str(exc)[:160]}

    re0, dian, haven, gying = await asyncio.gather(one("re0"), one("dian115"), one("hdhaven"), one("gying"))
    return {"re0": re0, "dian115": dian, "hdhaven": haven, "gying": gying}


@app.get("/api/re0/status")
async def re0_status(request: Request):
    require_auth(request)
    params = await asyncio.to_thread(site_channels.load_credentials, CREDENTIALS_FILE)
    if not site_channels.re0_configured(params):
        return {"connected": False, "error": "Re0 未配置，请在视界设置里填凭据"}
    try:
        me = await asyncio.to_thread(site_channels.re0_me, params)
        return {"connected": True, "status": me}
    except RuntimeError as exc:
        return {"connected": False, "error": str(exc)}


@app.post("/api/re0/resources/search")
async def re0_resource_search(request: Request):
    require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="搜索条件格式不正确")
    try:
        tmdb_id = int(body.get("tmdb_id") or 0)
    except (TypeError, ValueError):
        tmdb_id = 0
    media_type = str(body.get("media_type") or "")
    if tmdb_id <= 0 or media_type not in {"movie", "tv"}:
        raise HTTPException(status_code=400, detail="资源检索需要 TMDB ID 和媒体类型")
    params = await asyncio.to_thread(site_channels.load_credentials, CREDENTIALS_FILE)
    if not site_channels.channel_enabled(params, "re0") or not site_channels.re0_configured(params):
        return {"items": [], "error": None, "upstream_unavailable": False, "disabled": True}
    try:
        rows = await asyncio.to_thread(site_channels.re0_search, params, media_type, tmdb_id)
    except RuntimeError as exc:
        return {"items": [], "error": str(exc), "upstream_unavailable": True}
    items = [normalize_re0_resource(row) for row in rows]
    items = [item for item in items if str(item.get("pan_type") or "115") in {"115", "115网盘", "quark", "夸克", "夸克网盘", ""}]
    quark_items = [item for item in items if "pan.quark.cn/s/" in str(item.get("share_url") or "")]
    if quark_items:
        items = [item for item in items if peek_quark_link(str(item.get("share_url") or "")) is not False]
        uncached = [(str(i.get("share_url") or ""), str(i.get("password") or "")) for i in quark_items
                    if peek_quark_link(str(i.get("share_url") or "")) is None]
        if uncached:
            asyncio.create_task(validate_quark_links_background(uncached))
    return {"items": items, "error": None, "upstream_unavailable": False}


@app.post("/api/re0/resources/transfer")
async def re0_resource_transfer(request: Request):
    require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="转存内容格式不正确")
    item = body.get("resource") if isinstance(body.get("resource"), dict) else body
    resource = normalize_re0_resource(item)
    points = max(0, int(resource.get("points") or 0))
    paid_required = points > 0 and not bool(resource.get("unlocked"))
    if paid_required and body.get("confirm_paid") is not True:
        raise HTTPException(status_code=400, detail="该资源需要积分，确认后才能转存")
    share_url = str(resource.get("share_url") or "")
    password = str(resource.get("password") or resource.get("access_code") or "")
    if not ("115.com/s/" in share_url or "115cdn.com/s/" in share_url):
        slug = str(resource.get("slug") or "")
        if not slug:
            raise HTTPException(status_code=400, detail="资源缺少 Re0 slug，无法解锁")
        params = await asyncio.to_thread(site_channels.load_credentials, CREDENTIALS_FILE)
        if not site_channels.channel_enabled(params, "re0"):
            raise HTTPException(status_code=409, detail="Re0 渠道已停用，请在设置里打开开关")
        # 手动确认即授权花费该条积分，单条上限只拦未确认/自动解锁
        try:
            unlocked = await asyncio.to_thread(site_channels.re0_unlock, params, slug)
        except RuntimeError as exc:
            print(f"Re0 转存失败：{exc}", flush=True)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        share_url = unlocked["share_url"]
        password = unlocked["password"] or password
    if "pan.quark.cn/s/" in share_url:
        if await asyncio.to_thread(check_quark_link, share_url, password) is False:
            raise HTTPException(status_code=422, detail="夸克分享已失效，换一条资源试试")
        task = await create_media_transfer_task(
            source_url=share_url,
            title=str(body.get("title") or resource.get("title") or ""),
            tmdb_id=int(body.get("tmdb_id") or 0),
            media_type=str(body.get("media_type") or ""),
            year=str(body.get("year") or ""),
            source="manual", share_pw=password,
        )
        return {"ok": True, "result": {"message": "夸克资源已加入下载队列", "task": task}}
    try:
        result = await receive_to_115(
            share_url, password,
            title=str(body.get("title") or resource.get("title") or ""),
            tmdb_id=int(body.get("tmdb_id") or 0),
            media_type=str(body.get("media_type") or ""),
            year=str(body.get("year") or ""),
        )
    except RuntimeError as exc:
        print(f"115 转存失败：{exc}", flush=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True, "result": result}


SITE_NAMES = {"dian115", "hdhaven", "gying"}


def supported_share_url(url: str) -> str:
    """只保留夸克/115 分享，返回网盘名；其它网盘/磁力/外链返回空。"""
    url = str(url or "")
    if "pan.quark.cn/s/" in url:
        return "夸克"
    if "115.com/s/" in url or "115cdn.com/s/" in url or "anxia.com/s/" in url:
        return "115"
    return ""


def normalize_site_resource(item: dict[str, Any], site: str) -> dict[str, Any]:
    remark = str(item.get("remark") or item.get("message_text") or "")
    points_match = re.search(r"需(\d+)积分", remark)
    points = int(points_match.group(1)) if points_match else 0
    ref_match = re.search(r"horizon-ref=([^\s·]+)", remark)
    ref = ref_match.group(1) if ref_match else ""
    unlocked = "已解锁" in remark or points == 0
    share_url = str(item.get("share_url") or item.get("url") or "")
    provider = supported_share_url(share_url)
    is_115 = provider == "115"
    is_quark = provider == "夸克"
    episode = item.get("episode") if isinstance(item.get("episode"), dict) else {}
    normalized = normalize_re0_resource(item)
    normalized.update({
        "title": str(item.get("title") or item.get("name") or "未命名资源"),
        "id": f"{site}:{ref}" if ref else str(item.get("item_key") or share_url),
        "source": site,
        "provider": provider or str(item.get("provider") or "115"),
        "points": points,
        "unlocked": unlocked and (is_115 or is_quark),
        "ref": ref,
        "share_url": share_url if (is_115 or is_quark) else "",
        "page_url": str(item.get("page_url") or ("" if (is_115 or is_quark) else share_url)),
        "password": str(item.get("password") or ""),
        "episode_range": episode.get("source_text") or normalized.get("episode_range") or "",
        "remark": remark,
    })
    return normalized


@app.post("/api/sites/resources/search")
async def site_resource_search(request: Request):
    require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="搜索条件格式不正确")
    site = str(body.get("site") or "")
    if site not in SITE_NAMES:
        raise HTTPException(status_code=400, detail="未知资源站点")
    try:
        tmdb_id = int(body.get("tmdb_id") or 0)
    except (TypeError, ValueError):
        tmdb_id = 0
    media_type = str(body.get("media_type") or "")
    if tmdb_id <= 0 or media_type not in {"movie", "tv"}:
        raise HTTPException(status_code=400, detail="资源检索需要 TMDB ID 和媒体类型")
    creds = await asyncio.to_thread(site_channels.load_credentials, CREDENTIALS_FILE)
    configured = {
        "dian115": bool(str(creds.get("dian115_email") or "").strip() or str(creds.get("dian115_cookie") or "").strip()),
        "hdhaven": bool(str(creds.get("hdhaven_cookie") or "").strip()
                        or (str(creds.get("hdhaven_username") or "").strip() and str(creds.get("hdhaven_password") or ""))),
        "gying": bool(str(creds.get("gying_cookie") or "").strip() or str(creds.get("gying_username") or "").strip()),
    }[site]
    if not site_channels.channel_enabled(creds, site) or not configured:
        return {"items": [], "error": None, "upstream_unavailable": False, "disabled": True}
    try:
        params = await channel_params(site)
        try:
            rows = await asyncio.to_thread(site_channels.search_site, site, media_type, tmdb_id, params, str(body.get("title") or ""), str(body.get("year") or ""))
        except site_channels.HdhavenAuthError:
            params = await channel_params(site, force_hdhaven=True)
            rows = await asyncio.to_thread(site_channels.search_site, site, media_type, tmdb_id, params, str(body.get("title") or ""), str(body.get("year") or ""))
    except (RuntimeError, HTTPException) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return {"items": [], "error": detail, "upstream_unavailable": True}
    items = [normalize_site_resource(row, site) for row in rows]
    # 只保留夸克/115；未解锁的积分资源没有链接，解锁后是 115，保留
    items = [item for item in items if supported_share_url(item.get("share_url") or "") or item.get("ref")]
    quark_items = [item for item in items if "pan.quark.cn/s/" in str(item.get("share_url") or "")]
    if quark_items:
        items = [item for item in items if peek_quark_link(str(item.get("share_url") or "")) is not False]
        uncached = [(str(i.get("share_url") or ""), str(i.get("password") or "")) for i in quark_items
                    if peek_quark_link(str(i.get("share_url") or "")) is None]
        if uncached:
            asyncio.create_task(validate_quark_links_background(uncached))
    return {
        "items": items,
        "error": None,
        "upstream_unavailable": False,
    }


@app.post("/api/sites/resources/transfer")
async def site_resource_transfer(request: Request):
    require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="转存内容格式不正确")
    site = str(body.get("site") or "")
    if site not in SITE_NAMES:
        raise HTTPException(status_code=400, detail="未知资源站点")
    item = body.get("resource") if isinstance(body.get("resource"), dict) else {}
    resource = normalize_site_resource(item, site) if item.get("remark") else item
    points = max(0, int(resource.get("points") or 0))
    share_url = str(resource.get("share_url") or "")
    password = str(resource.get("password") or resource.get("access_code") or "")
    if "pan.quark.cn/s/" in share_url:
        if await asyncio.to_thread(check_quark_link, share_url, password) is False:
            raise HTTPException(status_code=422, detail="夸克分享已失效，换一条资源试试")
        task = await create_media_transfer_task(
            source_url=share_url,
            title=str(body.get("title") or resource.get("title") or ""),
            tmdb_id=int(body.get("tmdb_id") or 0),
            media_type=str(body.get("media_type") or ""),
            year=str(body.get("year") or ""),
            source="manual", share_pw=password,
        )
        return {"ok": True, "result": {"message": "夸克资源已加入下载队列", "task": task}}
    if not ("115.com/s/" in share_url or "115cdn.com/s/" in share_url):
        if points > 0 and body.get("confirm_paid") is not True:
            raise HTTPException(status_code=400, detail="该资源需要积分，确认后才能转存")
        ref = str(resource.get("ref") or "")
        if not ref:
            raise HTTPException(status_code=400, detail="资源缺少站点引用，无法解锁")
        try:
            tmdb_id = int(body.get("tmdb_id") or item.get("tmdb_id") or 0)
        except (TypeError, ValueError):
            tmdb_id = 0
        media_type = str(body.get("media_type") or item.get("media_type") or "tv")
        creds = await asyncio.to_thread(site_channels.load_credentials, CREDENTIALS_FILE)
        if not site_channels.channel_enabled(creds, site):
            raise HTTPException(status_code=409, detail=f"{site} 渠道已停用，请在设置里打开开关")
        params = await channel_params(site)
        if body.get("confirm_paid") is True:
            # 手动确认即授权花费该条积分；实际积分高于确认数仍在渠道层拦截
            params = {**params, "max_unlock_points": max(int(params.get("max_unlock_points") or 0), points)}
        try:
            try:
                row = await asyncio.to_thread(
                    site_channels.unlock_site, site, ref, points,
                    media_type if media_type in {"movie", "tv"} else "tv", tmdb_id, params,
                )
            except site_channels.HdhavenAuthError:
                params = await channel_params(site, force_hdhaven=True)
                if body.get("confirm_paid") is True:
                    params = {**params, "max_unlock_points": max(int(params.get("max_unlock_points") or 0), points)}
                row = await asyncio.to_thread(
                    site_channels.unlock_site, site, ref, points,
                    media_type if media_type in {"movie", "tv"} else "tv", tmdb_id, params,
                )
        except RuntimeError as exc:
            print(f"{site} 转存解锁失败：{exc}", flush=True)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        target = normalize_site_resource(row, site)
        share_url = target["share_url"]
        password = str(target.get("password") or password)
        if not share_url:
            raise HTTPException(status_code=422, detail="解锁失败，未拿到分享链接")
    if "pan.quark.cn/s/" in share_url:
        if await asyncio.to_thread(check_quark_link, share_url, password) is False:
            raise HTTPException(status_code=422, detail="夸克分享已失效，换一条资源试试")
        task = await create_media_transfer_task(
            source_url=share_url,
            title=str(body.get("title") or resource.get("title") or ""),
            tmdb_id=int(body.get("tmdb_id") or 0),
            media_type=str(body.get("media_type") or ""),
            year=str(body.get("year") or ""),
            source="manual", share_pw=password,
        )
        return {"ok": True, "result": {"message": "夸克资源已加入下载队列", "task": task}}
    try:
        result = await receive_to_115(
            share_url, password,
            title=str(body.get("title") or resource.get("title") or ""),
            tmdb_id=int(body.get("tmdb_id") or 0),
            media_type=str(body.get("media_type") or ""),
            year=str(body.get("year") or ""),
        )
    except RuntimeError as exc:
        print(f"115 转存失败：{exc}", flush=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True, "result": result}


@app.get("/api/integrations")
async def integrations(request: Request):
    require_auth(request)
    try:
        env = await read_horizon_env()
    except HTTPException:
        env = {}
    params = await asyncio.to_thread(site_channels.load_credentials, CREDENTIALS_FILE)
    channel_enabled = {site: site_channels.channel_enabled(params, site) for site in ("re0", "dian115", "hdhaven", "gying")}
    re0_connected = channel_enabled["re0"] and site_channels.re0_configured(params)
    site_available = {
        "dian115": channel_enabled["dian115"] and bool(str(params.get("dian115_email") or "").strip()
                                                       or str(params.get("dian115_cookie") or "").strip()),
        "gying": channel_enabled["gying"] and bool(str(params.get("gying_cookie") or "").strip() or str(params.get("gying_username") or "").strip()),
        "hdhaven": channel_enabled["hdhaven"] and bool(str(params.get("hdhaven_cookie") or "").strip()
                                                       or (str(params.get("hdhaven_username") or "").strip()
                                                           and str(params.get("hdhaven_password") or ""))),
    }
    return {
        "tmdb_configured": bool(str(env.get("ENV_TMDB_API_KEY") or "").strip()),
        "telegram_configured": bool(str(env.get("ENV_TG_API_ID") or "").strip() and str(env.get("ENV_TG_API_HASH") or "").strip()),
        "tg_logged": (CONFIG_DIR / "tg_session.session").exists() and (CONFIG_DIR / "tg_session.session").stat().st_size > 0,
        "emby_configured": all(emby_settings_from_env(env)[:2]),
        "gopeed_configured": bool(GOPEED_BASE_URL and GOPEED_TOKEN),
        "transfer_115_configured": bool(str(env.get("ENV_115_COOKIES") or "").strip()),
        "cloud_logins": {"Re0": re0_connected, **site_available},
        "channel_enabled": channel_enabled,
        "re0_configured": re0_connected,
    }


def connections_public(env: dict[str, str]) -> dict[str, Any]:
    base, emby_key, user_id = emby_settings_from_env(env)
    return {
        "emby_host": base,
        "emby_api_key": "",
        "emby_api_key_configured": bool(emby_key),
        "emby_user_id": user_id,
        "tmdb_api_key": "",
        "tmdb_api_key_configured": bool(str(env.get("ENV_TMDB_API_KEY") or "").strip()),
        "tmdb_api_base_url": (env.get("ENV_TMDB_API_BASE_URL") or "https://api.themoviedb.org/3").strip(),
        "tmdb_image_base_url": (env.get("ENV_TMDB_IMAGE_BASE_URL") or "https://image.tmdb.org/t/p").strip(),
        "tmdb_language": (env.get("ENV_TMDB_LANGUAGE") or "zh-CN").strip(),
        "tmdb_region": (env.get("ENV_TMDB_REGION") or "CN").strip(),
    }


@app.get("/api/connections")
async def get_connections(request: Request):
    require_auth(request)
    try:
        env = await read_horizon_env()
    except HTTPException:
        env = {}
    return connections_public(env)


@app.put("/api/connections")
async def update_connections(request: Request):
    require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="连接设置格式不正确")
    if load_ttd_connection().get("connected"):
        # 已连接 TTD 时同步字段锁定：与当前值不同的修改直接拒绝，断开后可改。
        current = connections_public(await read_horizon_env())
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
        await asyncio.to_thread(update_horizon_env, updates)
    return connections_public(await read_horizon_env())


@app.post("/api/connections/test")
async def test_connection(request: Request):
    require_auth(request)
    body = await request.json()
    target = str(body.get("target") or "")
    env = await read_horizon_env()
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            if target == "emby":
                base, saved_key, _ = emby_settings_from_env(env)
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
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="连接失败，检查地址和网络") from None
    if resp.status_code >= 400:
        raise HTTPException(status_code=422, detail=f"连接失败（HTTP {resp.status_code}），检查地址和密钥")
    return {"ok": True, "connected": True}


# ---- 可选连接 TTD：连上后 TMDB/Emby/115 Cookie/TG API 自动同步 ----
# 不连不影响视界独立运行；断开保留已同步的本地副本。
TTD_CONNECTION_FILE = CONFIG_DIR / "ttd_connection.json"
_TTD_SYNC_WORKER: asyncio.Task | None = None


def load_ttd_connection() -> dict[str, Any]:
    try:
        data = json.loads(TTD_CONNECTION_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_ttd_connection(data: dict[str, Any]) -> None:
    TTD_CONNECTION_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = TTD_CONNECTION_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(TTD_CONNECTION_FILE)


def ttd_public(conn: dict[str, Any]) -> dict[str, Any]:
    return {
        "connected": bool(conn.get("connected")),
        "base_url": str(conn.get("base_url") or ""),
        "username": str(conn.get("username") or ""),
        "last_sync_at": conn.get("last_sync_at") or "",
        "synced": conn.get("synced") or [],
        "last_error": str(conn.get("last_error") or ""),
    }


def ttd_sync_updates(env_items: dict[str, str], tmdb_cfg: dict[str, Any],
                     emby_users: list[dict[str, Any]], current_env: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """把 TTD 的配置映射到视界 horizon.env；只同步有值的项。"""
    updates: dict[str, str] = {}
    synced: list[str] = []

    def put(env_key: str, value: Any, label: str) -> None:
        text = str(value or "").strip()
        if text:
            updates[env_key] = text
            if label not in synced:
                synced.append(label)

    cfg = tmdb_cfg.get("config") if isinstance(tmdb_cfg.get("config"), dict) else {}
    put("ENV_TMDB_API_KEY", cfg.get("api_key") or env_items.get("ENV_TMDB_API_KEY"), "TMDB")
    put("ENV_TMDB_API_BASE_URL", cfg.get("api_base_url") or env_items.get("ENV_TMDB_API_BASE_URL"), "TMDB")
    put("ENV_TMDB_IMAGE_BASE_URL", cfg.get("image_base_url") or env_items.get("ENV_TMDB_IMAGE_BASE_URL"), "TMDB")
    put("EMBY_HOST", env_items.get("EMBY_HOST") or env_items.get("ENV_115_ORGANIZE_STRM_EMBY_HOST")
        or env_items.get("DASHBOARD_EMBY_HOST"), "Emby")
    put("EMBY_API_KEY", env_items.get("EMBY_API_KEY") or env_items.get("ENV_115_ORGANIZE_STRM_EMBY_API_KEY")
        or env_items.get("DASHBOARD_EMBY_API_KEY"), "Emby")
    user_ids = [str(u.get("UserId") or "") for u in emby_users if isinstance(u, dict) and u.get("UserId")]
    if user_ids:
        current = str(current_env.get("ENV_EMBY_USER_ID") or "").strip()
        put("ENV_EMBY_USER_ID", current if current in user_ids else user_ids[0], "Emby")
    put("ENV_115_COOKIES", env_items.get("ENV_115_COOKIES"), "115 Cookie")
    put("ENV_TG_API_ID", env_items.get("ENV_TG_API_ID"), "TG API")
    put("ENV_TG_API_HASH", env_items.get("ENV_TG_API_HASH"), "TG API")
    return updates, synced


async def ttd_fetch_and_sync(conn: dict[str, Any]) -> dict[str, Any]:
    base = str(conn.get("base_url") or "").strip().rstrip("/")
    username = str(conn.get("username") or "").strip()
    password = str(conn.get("password") or "")
    if not base.startswith(("http://", "https://")) or not username or not password:
        raise HTTPException(status_code=422, detail="填 TTD 地址、用户名和密码")
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
            login = await client.post(f"{base}/api/login", json={"username": username, "password": password})
            if login.status_code in (401, 403):
                raise HTTPException(status_code=422, detail="TTD 用户名或密码不正确")
            if login.status_code >= 400:
                raise HTTPException(status_code=502, detail=f"TTD 登录失败（HTTP {login.status_code}）")
            try:
                login_ok = (login.json() or {}).get("success")
            except ValueError:
                login_ok = None
            if login_ok is False:
                raise HTTPException(status_code=422, detail="TTD 用户名或密码不正确")
            env_resp = await client.get(f"{base}/api/env")
            if env_resp.status_code >= 400:
                raise HTTPException(status_code=502, detail="TTD 配置读取失败，检查账号权限")
            env_items: dict[str, str] = {}
            sections = (env_resp.json() or {}).get("sections") or {}
            for items in sections.values():
                for item in items or []:
                    if isinstance(item, dict) and item.get("key"):
                        env_items[str(item["key"])] = str(item.get("value") or "")
            tmdb_cfg: dict[str, Any] = {}
            tmdb_resp = await client.get(f"{base}/api/toolbox/tmdb/config")
            if tmdb_resp.status_code < 400:
                tmdb_cfg = tmdb_resp.json() or {}
            emby_users: list[dict[str, Any]] = []
            users_resp = await client.get(f"{base}/api/emby/users")
            if users_resp.status_code < 400:
                emby_users = (users_resp.json() or {}).get("data") or []
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="连不上 TTD，检查地址和网络") from None
    current_env = await read_horizon_env()
    updates, synced = ttd_sync_updates(env_items, tmdb_cfg, emby_users, current_env)
    if not updates:
        raise HTTPException(status_code=422, detail="TTD 里没读到可同步的配置")
    await asyncio.to_thread(update_horizon_env, updates)
    conn = {**conn, "base_url": base, "username": username, "connected": True,
            "last_sync_at": datetime.now(timezone.utc).isoformat(), "synced": synced, "last_error": ""}
    await asyncio.to_thread(save_ttd_connection, conn)
    logging.info("TTD 同步完成 synced=%s", ",".join(synced))
    return ttd_public(conn)


@app.get("/api/ttd")
async def ttd_status(request: Request):
    require_auth(request)
    return ttd_public(load_ttd_connection())


@app.post("/api/ttd/connect")
async def ttd_connect(request: Request):
    require_auth(request)
    body = await request.json()
    conn = {"base_url": str(body.get("base_url") or "").strip(),
            "username": str(body.get("username") or "").strip(),
            "password": str(body.get("password") or "")}
    if not conn["password"]:
        saved = load_ttd_connection()
        if saved.get("username") == conn["username"] and saved.get("base_url") == conn["base_url"].rstrip("/"):
            conn["password"] = str(saved.get("password") or "")
    return await ttd_fetch_and_sync(conn)


@app.post("/api/ttd/sync")
async def ttd_resync(request: Request):
    require_auth(request)
    conn = load_ttd_connection()
    if not conn.get("connected"):
        raise HTTPException(status_code=409, detail="还没连接 TTD")
    return await ttd_fetch_and_sync(conn)


@app.delete("/api/ttd")
async def ttd_disconnect(request: Request):
    require_auth(request)
    # 断开只删连接信息，已同步到视界的配置保留，字段恢复可改。
    try:
        TTD_CONNECTION_FILE.unlink()
    except OSError:
        pass
    return ttd_public({})


async def ttd_sync_worker() -> None:
    await asyncio.sleep(30)
    while True:
        conn = load_ttd_connection()
        if conn.get("connected"):
            try:
                with WORKERS["ttd"].measure():
                    await ttd_fetch_and_sync(conn)
            except Exception as exc:  # 自动同步失败不影响视界运行
                detail = exc.detail if isinstance(exc, HTTPException) else type(exc).__name__
                logging.warning("TTD 自动同步失败: %s", detail)
                conn["last_error"] = str(detail)
                try:
                    save_ttd_connection(conn)
                except OSError:
                    pass
        await asyncio.sleep(6 * 3600)


def _cd2_test_state_file() -> Path:
    return CD2_TOKEN_FILE.with_suffix(".test.json")


def _read_cd2_test_state() -> dict[str, Any]:
    try:
        return json.loads(_cd2_test_state_file().read_text(encoding="utf-8"))
    except Exception:
        return {}


@app.get("/api/cd2/token")
async def cd2_token_status(request: Request):
    require_auth(request)
    configured = bool(await asyncio.to_thread(cd2_client.read_token, CD2_TOKEN_FILE))
    state = _read_cd2_test_state() if configured else {}
    return {"configured": configured, "connected": bool(state.get("connected")), "tested_at": state.get("tested_at") or ""}


@app.put("/api/cd2/token")
async def save_cd2_token(request: Request):
    require_auth(request)
    payload = await request.json()
    token = str(payload.get("token", "")).strip() if isinstance(payload, dict) else ""
    if not token:
        return {"configured": bool(await asyncio.to_thread(cd2_client.read_token, CD2_TOKEN_FILE))}
    await asyncio.to_thread(cd2_client.store_token, CD2_TOKEN_FILE, token)
    _cd2_test_state_file().unlink(missing_ok=True)
    return {"configured": True, "connected": False}


@app.delete("/api/cd2/token")
async def delete_cd2_token(request: Request):
    require_auth(request)
    await asyncio.to_thread(cd2_client.clear_token, CD2_TOKEN_FILE)
    _cd2_test_state_file().unlink(missing_ok=True)
    return {"configured": False, "connected": False}


@app.post("/api/cd2/test")
async def cd2_test(request: Request):
    require_auth(request)
    token = await asyncio.to_thread(cd2_client.read_token, CD2_TOKEN_FILE)
    if not token:
        raise HTTPException(status_code=422, detail="先填 CD2 令牌并保存")
    try:
        await measured_cd2_uploads(token)
    except grpc.RpcError as exc:
        status, reason = cd2_client.grpc_error_reason(exc)
        raise HTTPException(status_code=status, detail=reason) from None
    except (OSError, ValueError):
        raise HTTPException(status_code=502, detail="CD2 连接失败") from None
    tested_at = datetime.now(timezone.utc).isoformat()
    try:
        _cd2_test_state_file().parent.mkdir(parents=True, exist_ok=True)
        _cd2_test_state_file().write_text(json.dumps({"connected": True, "tested_at": tested_at}), encoding="utf-8")
    except OSError:
        pass
    return {"ok": True, "connected": True, "tested_at": tested_at}


@app.get("/api/cd2/uploads")
async def cd2_uploads(request: Request):
    require_auth(request)
    token = await asyncio.to_thread(cd2_client.read_token, CD2_TOKEN_FILE)
    if not token:
        return {"configured": False, "tasks": [], "reason": "CD2 进度令牌未保存，请在设置中填写并保存"}
    try:
        tasks = await measured_cd2_uploads(token)
    except grpc.RpcError as exc:
        status, reason = cd2_client.grpc_error_reason(exc)
        raise HTTPException(status_code=status, detail=reason) from None
    except (OSError, ValueError):
        raise HTTPException(status_code=502, detail="读取 CD2 上传任务失败") from None
    return {"configured": True, "tasks": tasks, "global_speed": cd2_client.last_global_speed()}


def canonical_subscription_entries(state: dict[str, Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    raw_entries = state.get("subscriptions", [])
    if not isinstance(raw_entries, list):
        return entries
    for raw in raw_entries:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        if not title:
            continue
        try:
            tmdb_id = int(raw.get("tmdb_id") or 0)
        except (TypeError, ValueError):
            tmdb_id = 0
        normalized = normalize_subscription_title(title)
        key = (normalized, tmdb_id)
        if not normalized or key in seen:
            continue
        entry: dict[str, Any] = {"title": title, "tmdb_id": tmdb_id or None, "media_type": raw.get("media_type") if raw.get("media_type") in {"movie", "tv"} else None}
        if str(raw.get("poster_url") or "").strip():
            entry["poster_url"] = str(raw["poster_url"]).strip()
        if str(raw.get("year") or "").strip():
            entry["year"] = str(raw["year"]).strip()[:4]
        if raw.get("rating") is not None:
            try:
                entry["rating"] = float(raw["rating"])
            except (TypeError, ValueError):
                pass
        entries.append(entry)
        seen.add(key)
    return entries


async def load_canonical_subscriptions(current: dict[str, Any] | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """订阅只按 TMDB ID 存取，不再有黑白名单关键字。"""
    state = await asyncio.to_thread(read_phase1_state)
    entries = canonical_subscription_entries(state)
    # 只读路径(频道列表每次请求都走这里)不要每次都回写状态文件。
    changed = state.get("subscriptions") != entries
    state["subscriptions"] = entries
    if isinstance(state.get("settings"), dict):
        cleaned = {key: value for key, value in state["settings"].items() if key not in LEGACY_SETTING_KEYS}
        changed = changed or cleaned != state["settings"]
        state["settings"] = cleaned
    if changed:
        await asyncio.to_thread(write_phase1_state, state)
    return state, entries


async def save_canonical_subscriptions(
    state: dict[str, Any], entries: list[dict[str, Any]], current: dict[str, Any] | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    normalized = canonical_subscription_entries({"subscriptions": entries})
    state["subscriptions"] = normalized
    if isinstance(state.get("settings"), dict):
        state["settings"] = {key: value for key, value in state["settings"].items() if key not in LEGACY_SETTING_KEYS}
    await asyncio.to_thread(write_phase1_state, state)
    return {**DEFAULT_SETTINGS, **(state.get("settings") or {})}, normalized


@app.get("/api/subscriptions")
async def get_subscriptions(request: Request):
    require_auth(request)
    async with _SETTINGS_LOCK:
        current = await get_settings_data()
        _, entries = await load_canonical_subscriptions(current)
        ids = [int(entry["tmdb_id"]) for entry in entries if int(entry.get("tmdb_id") or 0) > 0]
        info = await asyncio.to_thread(CHANNEL_DB.media_info_by_tmdb_ids, ids) if ids else {}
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


@app.post("/api/subscriptions")
async def add_subscription(request: Request):
    require_auth(request)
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
    async with _SETTINGS_LOCK:
        current = await get_settings_data()
        state, entries = await load_canonical_subscriptions(current)
        exists = any(
            (tmdb_id > 0 and int(entry.get("tmdb_id") or 0) == tmdb_id)
            or (tmdb_id <= 0 and not entry.get("tmdb_id") and normalize_subscription_title(entry["title"]) == normalize_subscription_title(title))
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
        _, entries = await save_canonical_subscriptions(state, entries, current)
        return {"added": not exists, "tmdb_id": tmdb_id or None, "items": entries}


@app.delete("/api/subscriptions")
async def remove_subscription(request: Request):
    require_auth(request)
    body = await request.json()
    title = str(body.get("title", "")).strip() if isinstance(body, dict) else ""
    try:
        tmdb_id = int(body.get("tmdb_id") or 0) if isinstance(body, dict) else 0
    except (TypeError, ValueError):
        tmdb_id = 0
    if not title and not tmdb_id:
        raise HTTPException(status_code=400, detail="请提供要移除的订阅剧名或 TMDB ID")
    async with _SETTINGS_LOCK:
        current = await get_settings_data()
        state, entries = await load_canonical_subscriptions(current)
        if tmdb_id > 0:
            updated = [entry for entry in entries if int(entry.get("tmdb_id") or 0) != tmdb_id]
        else:
            normalized = normalize_subscription_title(title)
            updated = [entry for entry in entries if normalize_subscription_title(entry["title"]) != normalized]
        _, updated = await save_canonical_subscriptions(state, updated, current)
        return {"removed": len(entries) != len(updated), "removed_tmdb_id": tmdb_id or None, "items": updated}


async def read_horizon_env() -> dict[str, str]:
    path = CONFIG_DIR / "horizon.env"
    try:
        content = await asyncio.to_thread(path.read_text, encoding="utf-8")
    except OSError as exc:
        raise HTTPException(status_code=503, detail="无法读取视界配置文件 horizon.env") from exc
    return parse_user_env(content)


def emby_settings_from_env(env: dict[str, Any]) -> tuple[str, str, str]:
    """Read horizon.env names first, followed by compatible legacy aliases."""
    base = next((str(env.get(key) or "").strip() for key in (
        "EMBY_HOST", "ENV_EMBY_BASE_URL", "ENV_EMBY_URL",
        "ENV_115_ORGANIZE_STRM_EMBY_HOST", "ENV_115_ORGANIZE_STRM_EMBY_BASE_URL", "ENV_115_ORGANIZE_STRM_EMBY_URL",
    ) if str(env.get(key) or "").strip()), "").rstrip("/")
    api_key = next((str(env.get(key) or "").strip() for key in (
        "EMBY_API_KEY", "ENV_EMBY_API_KEY", "ENV_EMBY_TOKEN",
        "ENV_115_ORGANIZE_STRM_EMBY_API_KEY", "ENV_115_ORGANIZE_STRM_EMBY_TOKEN",
    ) if str(env.get(key) or "").strip()), "")
    user_id = next((str(env.get(key) or "").strip() for key in (
        "ENV_EMBY_USER_ID", "EMBY_USER_ID", "ENV_115_ORGANIZE_STRM_EMBY_USER_ID",
    ) if str(env.get(key) or "").strip()), "")
    return base, api_key, user_id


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


async def tmdb_request(path: str, params: dict[str, Any] | None = None) -> tuple[dict[str, Any], str]:
    env = await read_horizon_env()
    api_key = (env.get("ENV_TMDB_API_KEY") or "").strip()
    if not api_key:
        raise HTTPException(status_code=503, detail="视界 horizon.env 未配置 ENV_TMDB_API_KEY")
    api_base = (env.get("ENV_TMDB_API_BASE_URL") or "https://api.themoviedb.org/3").strip().rstrip("/")
    image_base = (env.get("ENV_TMDB_IMAGE_BASE_URL") or "https://image.tmdb.org/t/p").strip()
    query = {**(params or {}), "api_key": api_key}
    language = (env.get("ENV_TMDB_LANGUAGE") or "").strip()
    if language and "language" in query:
        query["language"] = language
    region = (env.get("ENV_TMDB_REGION") or "").strip()
    if region and path.lstrip("/").startswith("discover/") and "region" not in query:
        query["region"] = region
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(f"{api_base}/{path.lstrip('/')}", params=query)
        if response.status_code >= 400:
            logging.warning("TMDB request failed with HTTP %s path=%s", response.status_code, path)
            raise HTTPException(status_code=502, detail="TMDB 暂时不可用，请稍后重试")
        payload = response.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=502, detail="TMDB 返回的数据格式不正确")
        return payload, image_base
    except httpx.HTTPError as exc:
        # Do not log the request URL because TMDB's API key is sent in the query.
        logging.warning("TMDB request failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="连接 TMDB 失败，请稍后重试") from exc
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="TMDB 返回的数据格式不正确") from exc


@app.get("/api/discover")
async def discover(
    request: Request,
    media_type: str = "movie",
    genre: str = "",
    region: str = "",
    year: str = "",
    sort_by: str = "popularity.desc",
    page: int = 1,
):
    require_auth(request)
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
    payload, image_base = await tmdb_request(f"discover/{media_type}", params)
    items = normalize_tmdb_results({**payload, "results": [dict(x, media_type=media_type) for x in payload.get("results", [])]}, image_base)
    return {"source": "TMDB", "mode": "discover", "total": int(payload.get("total_results", len(items)) or 0), "page": page, "items": items}


@app.get("/api/discover/genres")
async def discover_genres(request: Request, media_type: str = "movie"):
    require_auth(request)
    if media_type not in {"movie", "tv"}:
        raise HTTPException(status_code=400, detail="媒体类型无效")
    payload, _ = await tmdb_request(f"genre/{media_type}/list", {"language": "zh-CN"})
    return {"items": payload.get("genres", [])}


@app.get("/api/discover/search")
async def discover_search(request: Request, q: str = "", media_type: str = "multi"):
    require_auth(request)
    query = q.strip()
    if not query:
        raise HTTPException(status_code=400, detail="请输入搜索关键词")
    if len(query) > 100:
        raise HTTPException(status_code=400, detail="搜索关键词不能超过 100 个字符")
    path = "search/multi" if media_type == "multi" else f"search/{media_type}"
    if media_type not in {"multi", "movie", "tv"}:
        raise HTTPException(status_code=400, detail="媒体类型无效")
    payload, image_base = await tmdb_request(
        path, {"query": query, "include_adult": "false", "language": "zh-CN", "page": 1},
    )
    items = normalize_tmdb_results(payload, image_base)
    return {"source": "TMDB", "mode": "search", "query": query, "total": int(payload.get("total_results", len(items)) or 0), "items": items}


@app.get("/api/media-resources/search")
async def search_media_resources(request: Request, q: str = "", tmdb_id: int | None = None, media_type: str = ""):
    require_auth(request)
    channels_data = await get_channels_data()
    ensure_unmatched_tmdb_backfill()
    groups = await asyncio.to_thread(CHANNEL_DB.search_resource_groups, q.strip(), list(channels_data), tmdb_id, 500, True)
    if media_type in {"movie", "tv"}:
        groups = [group for group in groups if group.get("media_type") in {None, "", media_type}]
    phase_state = await asyncio.to_thread(read_phase1_state)
    ignored = set(str(x) for x in phase_state.get("ignored", []))
    for group in groups:
        group["items"] = [item for item in group["items"] if f"{item.get('channel_id')}:{item.get('message_id')}" not in ignored and (item.get("link_type") == "quark" or supported_share_url(item.get("link") or ""))]
        group["share_count"] = len(group["items"])
    groups = [group for group in groups if group["share_count"]]
    return {"items": groups}


@app.get("/api/media/{media_type}/{media_id}")
async def media_detail(request: Request, media_type: str, media_id: int):
    require_auth(request)
    if media_type not in {"movie", "tv"}:
        raise HTTPException(status_code=400, detail="媒体类型无效")
    payload, image_base = await tmdb_request(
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
            "profile_url": tmdb_image_url(person.get("profile_path"), image_base),
        }
        for person in (credits.get("cast") or [])[:12]
        if isinstance(person, dict) and str(person.get("name") or "").strip()
    ]
    crew = [
        {
            "name": str(person.get("name") or "").strip(),
            "job": str(person.get("job") or "").strip(),
            "profile_url": tmdb_image_url(person.get("profile_path"), image_base),
        }
        for person in (credits.get("crew") or [])
        if isinstance(person, dict) and person.get("job") in {"Director", "Creator"}
        and str(person.get("name") or "").strip()
    ][:4]
    creators = [
        {"name": str(person.get("name") or "").strip(), "job": "主创",
         "profile_url": tmdb_image_url(person.get("profile_path"), image_base)}
        for person in (payload.get("created_by") or [])
        if isinstance(person, dict) and str(person.get("name") or "").strip()
    ]
    recommendations_payload = payload.get("recommendations") if isinstance(payload.get("recommendations"), dict) else {}
    recommendations = normalize_tmdb_results(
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
        "poster_url": tmdb_image_url(payload.get("poster_path"), image_base),
        "backdrop_url": tmdb_image_url(payload.get("backdrop_path"), image_base),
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


@app.get("/api/calendar")
async def calendar(request: Request):
    require_auth(request)
    start = datetime.now().date()
    end = start + timedelta(days=30)
    payload, image_base = await tmdb_request(
        "discover/tv", {
            "language": "zh-CN", "sort_by": "popularity.desc", "page": 1,
            "air_date.gte": start.isoformat(), "air_date.lte": end.isoformat(),
            "with_status": "0|1|2|3|4|5", "include_null_first_air_dates": "false",
        },
    )
    items = normalize_tmdb_results({**payload, "results": [dict(x, media_type="tv") for x in payload.get("results", [])]}, image_base)
    # TMDB discover does not return an episode calendar. Only entries with a real
    # next_episode_to_air date from detail are emitted, avoiding fabricated dates.
    async def get_airdate(item: dict[str, Any]) -> dict[str, Any] | None:
        try:
            detail, _ = await tmdb_request(f"tv/{int(item['tmdb_id'])}", {"language": "zh-CN"})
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


def emby_web_url(env: dict[str, Any], item_id: Any) -> str:
    """Public Emby web link for an item; empty unless EMBY_WEB_URL is set.

    The API base is usually an internal container address, so it must never
    be handed to the browser as an "open in Emby" link.
    """
    web = next((str(env.get(key) or "").strip().rstrip("/") for key in (
        "EMBY_WEB_URL", "ENV_EMBY_WEB_URL",
    ) if str(env.get(key) or "").strip()), "")
    if not web or not str(item_id or "").strip():
        return ""
    return f"{web}/web/index.html#!/item?id={item_id}"


async def get_emby_missing_data(media_type: str, media_id: int) -> dict[str, Any]:
    if media_type not in {"tv", "movie"}:
        return {"configured": False, "missing": [], "count": 0}
    # Horizon deployments commonly inject Emby credentials into the container
    # environment. Keep horizon.env compatibility while allowing runtime env vars
    # to provide the active connection settings.
    env = {**await read_horizon_env(), **os.environ}
    base, api_key, user_id = emby_settings_from_env(env)
    if not base or not api_key:
        return {"configured": False, "missing": [], "count": 0}
    headers = {"X-Emby-Token": api_key}
    try:
        async with httpx.AsyncClient(timeout=15, headers=headers) as client:
            item_type = "Series" if media_type == "tv" else "Movie"
            series_response = await client.get(
                f"{base}/Items", params={"IncludeItemTypes": item_type, "Recursive": "true", "Fields": "ProviderIds", "Limit": 10000},
            )
            series_response.raise_for_status()
            series_items = series_response.json().get("Items", [])
            series = next((x for x in series_items if str((x.get("ProviderIds") or {}).get("Tmdb", "")) == str(media_id)), None)
            if media_type == "movie":
                return {"configured": True, "matched": bool(series), "missing": [], "count": 0,
                        "present": [], "emby_item_id": (series or {}).get("Id") or "",
                        "emby_url": emby_web_url(env, (series or {}).get("Id"))}
            if series:
                episode_response = await client.get(
                    f"{base}/Shows/{series['Id']}/Episodes", params={"Fields": "ParentIndexNumber,IndexNumber", "UserId": user_id},
                )
                episode_response.raise_for_status()
                existing = {(int(x.get("ParentIndexNumber") or 0), int(x.get("IndexNumber") or 0)) for x in episode_response.json().get("Items", []) if x.get("IndexNumber") is not None}
            else:
                existing = set()
        tmdb, _ = await tmdb_request(f"tv/{media_id}", {"language": "zh-CN"})
        last_aired = tmdb.get("last_episode_to_air") or {}
        aired_season = int(last_aired.get("season_number") or 0)
        aired_episode = int(last_aired.get("episode_number") or 0)
        missing = []
        transferable_missing = []
        for season in tmdb.get("seasons", []):
            season_number = int(season.get("season_number") or 0)
            episode_count = int(season.get("episode_count") or 0)
            if season_number <= 0:
                continue
            for episode_number in range(1, episode_count + 1):
                if (season_number, episode_number) in existing:
                    continue
                transferable_missing.append({"season": season_number, "episode": episode_number})
                if aired_season and (season_number, episode_number) > (aired_season, aired_episode):
                    continue
                missing.append({"season": season_number, "episode": episode_number})
        present = [{"season": season_number, "episode": episode_number}
                   for season_number, episode_number in sorted(existing) if season_number > 0]
        return {"configured": True, "matched": bool(series), "missing": missing, "count": len(missing),
                "transferable_missing": transferable_missing, "present": present,
                "emby_item_id": (series or {}).get("Id") or "",
                "emby_url": emby_web_url(env, (series or {}).get("Id"))}
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        logging.warning("Emby missing-episode lookup failed (%s)", type(exc).__name__)
        return {"configured": True, "missing": [], "count": 0, "error": "Emby 暂时不可用"}


@app.get("/api/emby/missing/{media_type}/{media_id}")
async def emby_missing(request: Request, media_type: str, media_id: int):
    require_auth(request)
    return await get_emby_missing_data(media_type, media_id)


_CHANNEL_MATCH_CACHE: dict[str, tuple[float, dict[str, Any] | None]] = {}
_CHANNEL_MATCH_INFLIGHT: dict[str, asyncio.Future] = {}
_IDENTIFICATION_RATE_LOCK = threading.Lock()
_IDENTIFICATION_RATE_NEXT: dict[str, float] = {}


async def identification_rate_wait(kind: str, rps: Any) -> None:
    try:
        rate = max(0.1, float(rps or (20 if kind == "tmdb" else 10)))
    except (TypeError, ValueError):
        rate = 10.0
    # A delayed wakeup must not let multiple waiting workers send at once.
    while True:
        with _IDENTIFICATION_RATE_LOCK:
            now = time.monotonic()
            wait = _IDENTIFICATION_RATE_NEXT.get(kind, now) - now
            if wait <= 0:
                _IDENTIFICATION_RATE_NEXT[kind] = now + 1.05 / rate
                return
        await asyncio.sleep(wait)

_SHORT_DRAMA_DIRECTORY_RE = re.compile(
    r"(?:短剧|短劇|短剧合集|短劇合集|短剧目录|短劇目錄)|[（(]\s*\d+\s*集\s*[）)]",
    re.IGNORECASE,
)
_EPISODE_TAIL_RE = re.compile(
    r"\s+(?:s\d{1,2}\s*(?:e(?:p)?\d{1,4}(?:\s*[-~至到]\s*(?:e(?:p)?)?\d{1,4})?|全\d{1,4}集)"
    r"|e(?:p)?\d{1,4}(?:\s*[-~至到]\s*(?:e(?:p)?)?\d{1,4})?"
    r"|全\d{1,4}集|\d{1,4}集全|年番\d*).*$",
    re.IGNORECASE,
)
_QUALITY_TAIL_RE = re.compile(
    r"\s+(?:(?:8k|4k|2k|2160p|1440p|1080p|720p)[a-z0-9]*|60fps|60帧).*$",
    re.IGNORECASE,
)
_ANIMATION_HINT_RE = re.compile(r"(?:动漫|动画|国漫|番剧|日本动画|动画版|动漫版|anime)", re.IGNORECASE)
_LIVE_ACTION_HINT_RE = re.compile(r"(?:真人版|电视剧版|真人剧)", re.IGNORECASE)
_EPISODE_MAX_RE = re.compile(r"(?i)(?:s\d{1,2}\s*)?e(?:p)?\s*(\d{1,4})(?:\s*[-~至到]\s*(?:e(?:p)?\s*)?(\d{1,4}))?")


def clean_channel_title(value: str) -> str:
    """Reduce a channel directory title to a TMDB-searchable series/movie name."""
    title = unicodedata.normalize("NFKC", str(value or "")).strip()
    title = re.sub(r"https?://\S+|www\.\S+", " ", title, flags=re.IGNORECASE)
    title = re.sub(r"(?:提取码|密码|访问码)\s*[:：]?\s*[A-Za-z0-9]{3,16}", " ", title)
    title = re.sub(r"(?i)\b(?:4K|8K|2K|HDR(?:10)?|SDR|1080P|720P|60FPS)\b", " ", title)
    # Drop invisible format marks (e.g. U+200E) some channels embed.
    title = "".join(char for char in title if unicodedata.category(char) != "Cf").strip()
    if not title or _SHORT_DRAMA_DIRECTORY_RE.search(title):
        return ""
    title = re.sub(r"^(?:片名|剧名|名称)\s*[:：]\s*", "", title)
    # Remove the outer 《…》 marker when it is the title wrapper.
    if title.startswith("《") and "》" in title:
        title = title[1:title.find("》")]
    # 【演员 / 演员】【4K SDR】tag groups are metadata, never the title.
    # Strip them before the slash split, or the slash inside a cast tag
    # truncates the title to "剧名 【演员" and the TMDB search misses.
    unbracketed = re.sub(r"【[^】]*】|\[[^\]]*\]", " ", title).strip()
    if unbracketed:
        title = unbracketed
    # Channel posts often put aliases in one slash-separated directory label.
    title = re.split(r"\s*/\s*", title, maxsplit=1)[0].strip()
    # "剧名 (2026)悬疑 奇幻 演员 4KHDR 更新04集": everything after the year
    # parenthesis is metadata, the name is the prefix before it.
    year_paren = re.search(r"\s*[（(]\s*(?:19|20)\d{2}\s*[）)]\s*(.+)$", title)
    if year_paren and title[:year_paren.start()].strip():
        title = title[:year_paren.start()].strip()
    # Remove year parentheses before stripping episode and quality suffixes.
    title = re.sub(r"\s*[（(]\s*(?:19|20)\d{2}\s*[）)]", " ", title)
    # 更至/更新至/更到 is a hard boundary. Everything after it is episode metadata.
    title = re.split(r"\s+(?:已?更至|更新至|更新到|更到|至)\s*", title, maxsplit=1, flags=re.IGNORECASE)[0]
    title = re.split(r"\s+(?:已更新|更新|更至|更到)\s*(?=EP?\s*\d|第?\s*\d)", title, maxsplit=1, flags=re.IGNORECASE)[0]
    title = re.sub(r"(?<=\S)第\s*\d{1,4}\s*集.*$", "", title)
    title = _EPISODE_TAIL_RE.sub("", title)
    title = _QUALITY_TAIL_RE.sub("", title)
    # Variety episode labels, air dates, and segment subtitles are not part of the TMDB title.
    title = re.sub(r"\s*第\s*[0-9一二三四五六七八九十百]+\s*(?:季|期)(?:\s*第\s*[0-9一二三四五六七八九十百]+\s*期)?\s*.*$", "", title, flags=re.IGNORECASE)
    title = re.sub(r"\s+(?:20\d{2}[-年/.])\d{1,2}(?:[-月/.])\d{1,2}日?.*$", "", title)
    title = re.sub(r"\s+20\d{6}(?:日|期)?(?:\s|$).*$", "", title)
    title = re.sub(r"\s+(?:EP?\s*\d{1,4}|第\s*\d{1,4}\s*集|更新片段|未播片段|加更|纯享版|会员版|未删减版|完整版).*$", "", title, flags=re.IGNORECASE)
    # Standalone release years are evidence, never part of the TMDB query.
    title = re.sub(r"(?<![A-Za-z0-9])(?:19|20)\d{2}(?!\d)", " ", title)
    # Tags such as [4K] and [志怪] can occur before or after the suffix.
    title = re.sub(r"\[[^\]]*\]", "", title)
    title = re.sub(r"\s+第\s*\d+\s*(?:季)?\s*集.*$", "", title, flags=re.IGNORECASE)
    title = re.sub(r"\s+EP?\s*\d+(?:\s*[-~至到]\s*EP?\s*\d+)?\s*$", "", title, flags=re.IGNORECASE)
    title = re.sub(r"(?:国漫|动漫|动画|番剧|动画版|动漫版|真人版|电视剧版|anime)", "", title, flags=re.IGNORECASE)
    return re.sub(r"[\s\-_|·:：]+$", "", title).strip()


def normalize_media_name(value: str) -> str:
    value = clean_channel_title(value).casefold()
    return re.sub(r"[\W_]+", "", value, flags=re.UNICODE)


def explicit_title_year(title: str) -> str:
    text = unicodedata.normalize("NFKC", str(title or ""))
    # Ignore years embedded in episode identifiers such as EP2024 and S01E2024.
    match = re.search(r"(?<![A-Za-z0-9])((?:19|20)\d{2})(?!\d)(?=$|[\s)）\]】,，])", text)
    if not match:
        return ""
    prefix = text[max(0, match.start() - 8):match.start()]
    return "" if re.search(r"(?i)(?:EP?|S\d{1,2}E)$", prefix) else match.group(1)


def title_evidence(title: str, text: str = "", source: str = "title") -> dict[str, Any]:
    raw = unicodedata.normalize("NFKC", str(title or ""))
    quality = sorted(set(re.findall(r"(?i)(?:4K|8K|2K|HDR(?:10)?|SDR|1080P|720P|中字|双语|简体|繁体)", raw)))
    season = None
    sm = re.search(r"(?i)(?:第\s*([0-9一二三四五六七八九十]+)\s*季|S(\d{1,2}))", raw)
    if sm:
        token = sm.group(1) or sm.group(2)
        try:
            season = int(token)
        except ValueError:
            season = {"一":1,"二":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9,"十":10}.get(token)
    episode = shared_episode_max(raw)
    return {"year": explicit_title_year(raw), "season": season, "episode": episode or None, "quality": quality, "source": source}


def classify_channel_resource(raw: str, text: str = "") -> tuple[str, str]:
    title = unicodedata.normalize("NFKC", str(raw or ""))
    body = unicodedata.normalize("NFKC", str(text or ""))
    value = f"{title} {body}"
    if _SHORT_DRAMA_DIRECTORY_RE.search(value):
        return "filtered", "短剧/集数过滤"
    if re.search(r"(?i)(?:音乐专辑|FLAC|MP3|演唱会|歌曲合集)", value):
        return "filtered", "疑似音乐非影视资源"
    if re.search(r"(?i)(?:电子书|EPUB|小说|漫画书)", title) or re.search(r"(?i)(?:电子书|EPUB|漫画书)", body):
        return "filtered", "疑似书籍非影视资源"
    if re.search(r"(?:影视合集|电影合集|剧集合集|\d{2,}部)", value):
        return "filtered", "合集资源待筛选"
    return "", ""


def shared_episode_max(title: str) -> int:
    text = unicodedata.normalize("NFKC", str(title or ""))
    highest = 0
    for match in _EPISODE_MAX_RE.finditer(text):
        first = int(match.group(1))
        last = int(match.group(2) or first)
        highest = max(highest, first, last)
    for match in re.finditer(r"(?i)(?:更新至|更至|更到|至|第)\s*(\d{1,4})(?!\d|\s*季)\s*(?:集|话|話|EP)?", text):
        highest = max(highest, int(match.group(1)))
    return highest


async def identification_tmdb_request(
    path: str, params: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    """Rate-limit every TMDB request issued by channel identification."""
    settings = await get_settings_data()
    await identification_rate_wait("tmdb", settings.get("identification_tmdb_rps"))
    return await tmdb_request(path, params)


def _candidate_media_label(candidate: dict[str, Any]) -> str:
    if candidate.get("media_type") == "movie":
        return "电影"
    genre_ids = candidate.get("genre_ids") or []
    return "动画剧集" if 16 in genre_ids else "电视剧"


async def enrich_tmdb_candidate(candidate: dict[str, Any], image_base: str) -> dict[str, Any]:
    result = dict(candidate)
    if result.get("media_type") != "tv":
        result["episode_count"] = 0
        result["media_label"] = _candidate_media_label(result)
        return result
    try:
        detail, resolved_image_base = await identification_tmdb_request(f"tv/{int(result['tmdb_id'])}", {"language": "zh-CN"})
        result["episode_count"] = int(detail.get("number_of_episodes") or sum(int(season.get("episode_count") or 0) for season in detail.get("seasons", []) if isinstance(season, dict)))
        result["genre_ids"] = [int(genre.get("id")) for genre in detail.get("genres", []) if isinstance(genre, dict) and str(genre.get("id") or "").isdigit()] or result.get("genre_ids", [])
        result["poster_url"] = tmdb_image_url(detail.get("poster_path"), resolved_image_base) or result.get("poster_url", "")
        result["year"] = str(detail.get("first_air_date") or result.get("year") or "")[:4]
    except (HTTPException, TypeError, ValueError):
        result["episode_count"] = 0
    result["media_label"] = _candidate_media_label(result)
    return result


def subscribed_entries_for_title(title: str) -> list[dict[str, Any]]:
    state = read_phase1_state()
    wanted = normalize_subscription_title(clean_channel_title(title))
    if not wanted:
        return []
    entries = []
    for entry in canonical_subscription_entries(state):
        if normalize_subscription_title(entry.get("title") or "") == wanted and int(entry.get("tmdb_id") or 0) > 0:
            entries.append(entry)
    return entries


def subscribed_tmdb_ids_for_title(title: str) -> set[int]:
    return {int(entry["tmdb_id"]) for entry in subscribed_entries_for_title(title)}


def subscribed_tmdb_ids() -> set[int]:
    state = read_phase1_state()
    return {int(entry["tmdb_id"]) for entry in canonical_subscription_entries(state) if int(entry.get("tmdb_id") or 0) > 0}


async def candidate_from_tmdb_id(tmdb_id: int, media_type: str, image_base: str) -> dict[str, Any] | None:
    if tmdb_id <= 0 or media_type not in {"movie", "tv"}:
        return None
    try:
        detail, resolved_image_base = await identification_tmdb_request(f"{media_type}/{tmdb_id}", {"language": "zh-CN"})
    except HTTPException:
        return None
    title = str((detail.get("title") if media_type == "movie" else detail.get("name")) or "").strip()
    if not title:
        return None
    year = str((detail.get("release_date") if media_type == "movie" else detail.get("first_air_date")) or "")[:4]
    genres = detail.get("genres") if isinstance(detail.get("genres"), list) else []
    genre_ids = [int(item["id"]) for item in genres if isinstance(item, dict) and str(item.get("id") or "").isdigit()]
    return {
        "tmdb_id": tmdb_id, "media_type": media_type, "title": title, "year": year,
        "poster_url": tmdb_image_url(detail.get("poster_path"), resolved_image_base or image_base),
        "rating": detail.get("vote_average"), "genre_ids": genre_ids,
        "episode_count": int(detail.get("number_of_episodes") or 0), "media_label": _candidate_media_label({"media_type": media_type, "genre_ids": genre_ids}),
    }


async def resolve_channel_candidates(raw_title: str, candidates: list[dict[str, Any]], image_base: str) -> dict[str, Any] | None:
    subscribed_entries = subscribed_entries_for_title(raw_title)
    if len(subscribed_entries) == 1:
        entry = subscribed_entries[0]
        candidate = next((item for item in candidates if int(item.get("tmdb_id") or 0) == int(entry["tmdb_id"])), None)
        if candidate is None:
            candidate = await candidate_from_tmdb_id(int(entry["tmdb_id"]), str(entry.get("media_type") or ""), image_base)
        else:
            candidate = await enrich_tmdb_candidate(candidate, image_base)
        if candidate:
            return {**candidate, "match_status": "matched", "match_reason": "按视界订阅 TMDB ID 精确选择"}
        fallback_candidates = await asyncio.gather(*(enrich_tmdb_candidate(item, image_base) for item in candidates[:10])) if candidates else []
        if not any(int(item.get("tmdb_id") or 0) == int(entry["tmdb_id"]) for item in fallback_candidates):
            fallback_candidates.append({"tmdb_id": int(entry["tmdb_id"]), "media_type": entry.get("media_type"), "title": entry.get("title") or raw_title, "year": entry.get("year") or "", "poster_url": entry.get("poster_url") or "", "rating": entry.get("rating"), "episode_count": 0, "media_label": "剧集" if entry.get("media_type") == "tv" else "电影"})
        return {"match_status": "needs_confirmation", "match_reason": "已订阅版本详情暂不可用，确认后再使用 TMDB ID", "match_candidates": [{key: item.get(key) for key in ("tmdb_id", "media_type", "title", "year", "poster_url", "rating", "episode_count", "media_label")} for item in fallback_candidates]}
    if not candidates:
        if len(subscribed_entries) > 1:
            subscribed_candidates = []
            for entry in subscribed_entries:
                candidate = await candidate_from_tmdb_id(int(entry["tmdb_id"]), str(entry.get("media_type") or ""), image_base)
                if candidate:
                    subscribed_candidates.append(candidate)
            requested_year = explicit_title_year(raw_title)
            year_matches = [item for item in subscribed_candidates if requested_year and str(item.get("year") or "") == requested_year]
            if len(year_matches) == 1:
                return {**year_matches[0], "match_status": "matched", "match_reason": f"标题年份 {requested_year} 唯一命中已订阅版本"}
            return {"match_status": "needs_confirmation", "match_reason": "该剧名订阅了多个 TMDB 版本，请确认频道对应版本", "match_candidates": [{key: item.get(key) for key in ("tmdb_id", "media_type", "title", "year", "poster_url", "rating", "episode_count", "media_label")} for item in subscribed_candidates]}
        return None
    enriched = await asyncio.gather(*(enrich_tmdb_candidate(candidate, image_base) for candidate in candidates[:10]))
    query_key = normalize_media_name(raw_title)
    exact = [item for item in enriched if normalize_media_name(item.get("title") or "") == query_key]
    pool = exact or enriched
    if len(subscribed_entries) > 1:
        explicit = list(pool)
        known = {int(item.get("tmdb_id") or 0) for item in explicit}
        for entry in subscribed_entries:
            ident = int(entry.get("tmdb_id") or 0)
            if ident not in known:
                candidate = await candidate_from_tmdb_id(ident, str(entry.get("media_type") or ""), image_base)
                if candidate:
                    explicit.append(candidate)
        requested_year = explicit_title_year(raw_title)
        year_matches = [item for item in explicit if requested_year and str(item.get("year") or "") == requested_year]
        if len(year_matches) == 1:
            return {**year_matches[0], "match_status": "matched", "match_reason": f"标题年份 {requested_year} 唯一命中已订阅版本"}
        return {"match_status":"needs_confirmation","match_reason":"该剧名订阅了多个 TMDB 版本，请确认频道对应版本", "match_candidates":[{key:item.get(key) for key in ("tmdb_id","media_type","title","year","poster_url","rating","episode_count","media_label")} for item in explicit]}
    requested_year = explicit_title_year(raw_title)
    year_pool = [item for item in pool if str(item.get("year") or "") == requested_year] if requested_year else []
    if len(year_pool) == 1:
        return {**year_pool[0], "match_status": "matched", "match_reason": f"标题年份 {requested_year} 唯一命中"}
    if len(year_pool) > 1:
        pool = year_pool
    elif requested_year and any(str(item.get("year") or "").strip() for item in pool):
        return {
            "match_status": "needs_confirmation",
            "match_reason": f"标题年份 {requested_year} 未命中 TMDB 候选，请人工确认",
            "match_candidates": [{key: item.get(key) for key in ("tmdb_id", "media_type", "title", "year", "poster_url", "rating", "episode_count", "media_label")} for item in pool],
        }
    if len(pool) == 1:
        return {**pool[0], "match_status": "matched", "match_reason": "单一 TMDB 候选"}
    subscribed_ids = {int(entry["tmdb_id"]) for entry in subscribed_entries}
    subscribed_candidates = [item for item in pool if int(item.get("tmdb_id") or 0) in subscribed_ids]
    if len(subscribed_candidates) == 1:
        return {**subscribed_candidates[0], "match_status": "matched", "match_reason": "按视界订阅 TMDB ID 精确选择"}
    has_anime_hint = bool(_ANIMATION_HINT_RE.search(unicodedata.normalize("NFKC", raw_title)))
    has_live_hint = bool(_LIVE_ACTION_HINT_RE.search(unicodedata.normalize("NFKC", raw_title)))
    if has_anime_hint and has_live_hint:
        return {"match_status":"needs_confirmation","match_reason":"标题资源类型提示相互冲突，请人工确认", "match_candidates":[{key:item.get(key) for key in ("tmdb_id","media_type","title","year","poster_url","rating","episode_count","media_label")} for item in pool]}
    if has_anime_hint:
        animation = [item for item in pool if item.get("media_type") == "tv" and 16 in (item.get("genre_ids") or [])]
        if len(animation) == 1:
            return {**animation[0], "match_status": "matched", "match_reason": "标题明确标注动画类型"}
        if animation:
            pool = animation
    elif has_live_hint:
        live = [item for item in pool if item.get("media_type") == "tv" and 16 not in (item.get("genre_ids") or [])]
        if len(live) == 1:
            return {**live[0], "match_status": "matched", "match_reason": "标题明确标注真人剧类型"}
        if live:
            pool = live
    return {
        "match_status": "needs_confirmation",
        "match_reason": "同名 TMDB 版本无法可靠区分，请人工确认",
        "check_episode": True,
        "match_candidates": [{key: item.get(key) for key in ("tmdb_id", "media_type", "title", "year", "poster_url", "rating", "episode_count", "media_label")} for item in pool],
    }


def apply_episode_evidence(result: dict, episode: int | None) -> dict:
    """Shared candidate sets must never carry one message's episode into another."""
    if not result.get("check_episode") or not episode:
        return result
    pool = result["match_candidates"]
    if any(c["media_type"] == "tv" and not c.get("episode_count") for c in pool):
        return result
    viable = [c for c in pool if c["media_type"] != "tv" or episode <= c["episode_count"]]
    if len(viable) == 1:
        return {**viable[0], "match_status": "matched", "match_reason": f"分享集数第{episode}集超过其它候选总集数"}
    return {**result, "match_candidates": viable or pool}


_recognizer: channel_ai.TitleRecognizer | None = None


def ai_recognizer() -> channel_ai.TitleRecognizer:
    global _recognizer
    if _recognizer is None or _recognizer.db is not CHANNEL_DB:
        _recognizer = channel_ai.TitleRecognizer(CHANNEL_DB, ai_config)
    return _recognizer


def ai_config():
    return {**channel_ai.DEFAULTS, **(read_phase1_state().get('settings') or {})}


def ai_usage_snapshot(settings: dict | None = None) -> dict:
    cfg = ai_config() if settings is None else {**channel_ai.DEFAULTS, **settings}
    usage = CHANNEL_DB.ai_usage(channel_ai.usage_day(), cfg['ai_daily_request_budget'])
    state = CHANNEL_DB.ai_schedule()
    summary = CHANNEL_DB.ai_summary()
    reason, delay = channel_ai.gate(cfg, state, usage)
    size = channel_ai.target(cfg, state)
    active = _recognizer.active if _recognizer and _recognizer.db is CHANNEL_DB else 0
    if not reason and summary['waiting'] and not active:
        if summary['pending_titles'] < size:
            delay = max(0, summary['oldest'] + cfg['ai_batch_wait_seconds'] - channel_ai.now())
        reason = '等待实时聚合' if delay else '等待发送'
    return {**usage, **summary, 'batch_size': size, 'last_batch': state.get('last_size', 0), 'active': active,
            'paused_reason': reason, 'retry_seconds': max(0, int(delay + 0.99))}


def ai_ticket(raw, original, priority):
    title = clean_channel_title(raw).partition('\n')[0][:240]
    year = explicit_title_year(raw)
    evidence = {**original, 'ai_source_title': title, 'ai_source_year': year}
    return (normalize_media_name(title), title, year, evidence, priority, channel_ai.now())


async def apply_ai_answer(name, hint, image_base):
    # Do not keep all episodes of a long-running show resident. Reuse verification per year.
    verified = {}
    while members := await asyncio.to_thread(CHANNEL_DB.ai_members, name):
        groups = {}
        for ref in members:
            key = (ref['title'], ref['year'], ref['original'])
            original = json.loads(ref['original'])
            if ref['tmdb_id'] or ref['link_status'] in (None, 'invalid'):
                outcome = 'matched' if ref['tmdb_id'] else 'filtered'
                await asyncio.to_thread(CHANNEL_DB.update_identification_result, [ref], None, '', outcome, ai_done=True)
                continue
            if key not in verified:
                mapping = await asyncio.to_thread(CHANNEL_DB.get_title_tmdb_mapping, ref['title'])
                if mapping:
                    verified[key] = {**mapping, 'match_status': 'matched', 'match_reason': '已记住的人工版本映射'}
                else:
                    raw = f"{ref['title']} {ref['year']}".strip()
                    verified[key] = await verify_ai_hint(hint, original, raw, image_base)
            result = apply_episode_evidence(verified[key], ref['episode'])
            outcome = result['match_status']
            if hint.get('exhausted') and outcome in {'unmatched', 'failed'}:
                result = {**result, 'match_status': 'failed',
                          'match_reason': hint.get('error') or 'AI 重试次数已用完，当前标题仍无可用 TMDB 匹配'}
                outcome = 'failed'
            if outcome == 'failed' and ref['match_status'] == 'needs_confirmation':
                # Keep the previously verified candidates, even if rules now find nothing.
                await asyncio.to_thread(CHANNEL_DB.update_identification_result, [ref], None, '', 'needs_confirmation',
                                        ai_done=True, blocked=bool(hint.get('exhausted')), preserve=True)
                continue
            groups.setdefault((key, ref['episode'] if verified[key].get('check_episode') else None), (result, []))[1].append(ref)
        for result, refs in groups.values():
            outcome = result['match_status']
            try:
                if outcome == 'matched':
                    await asyncio.to_thread(CHANNEL_DB.save_tmdb_name_cache, result['media_type'], result['tmdb_id'],
                                            result['title'], result.get('year') or '')
                await asyncio.to_thread(CHANNEL_DB.update_identification_result, refs, result, result.get('match_reason', ''),
                                        outcome, ai_done=True, blocked=bool(hint.get('exhausted')))
            except sqlite3.Error:
                await asyncio.to_thread(CHANNEL_DB.update_identification_result, refs, None, 'AI 结果写入 SQLite 失败',
                                        'failed', ai_done=True, blocked=True)


async def drain_ai_queue(*, flush=False):
    """Drain available work, returning the next wake-up delay. No sleeping under locks."""
    recognizer = ai_recognizer()
    async with recognizer.drain_lock:
        try:
            env = await read_horizon_env()
        except HTTPException:
            env = {}
        image_base = env.get('ENV_TMDB_IMAGE_BASE_URL') or 'https://image.tmdb.org/t/p'
        while True:
            cfg = await recognizer.config()
            state = await asyncio.to_thread(CHANNEL_DB.ai_schedule)
            size = channel_ai.target(cfg, state)
            window = await asyncio.to_thread(CHANNEL_DB.ai_window, size * 2)
            if not window:
                return None
            if not cfg.get('ai_identification_enabled') or not cfg.get('tmdb_auto_match_enabled', True):
                return 60
            remaining = min(w['oldest'] for w in window) + cfg['ai_batch_wait_seconds'] - channel_ai.now()
            immediate = flush or remaining <= 0 or any(w['attempts'] or w['rank'] < 0 for w in window)
            answers, delay = await recognizer.dispatch({w['name']: w['title'] for w in window},
                {w['name']: w['attempts'] for w in window}, clean_channel_title, durable=True,
                slots={w['name']: w['slot'] for w in window}, flush=immediate)
            if not answers:
                return max(0.1, remaining)
            progressed = False
            for name, answer in answers.items():
                if answer.get('deferred') or (answer.get('retryable') and not answer.get('exhausted')):
                    continue
                await apply_ai_answer(name, answer, image_base)
                progressed = True
            if delay and not progressed:
                return delay


async def ai_queue_worker(recognizer):
    while recognizer.db is CHANNEL_DB:
        recognizer.wake.clear()
        try:
            delay = await drain_ai_queue(flush=not _IDENTIFICATION_ACTIVE and bool(
                (await asyncio.to_thread(CHANNEL_DB.get_identification_job) or {}).get('ai_waiting')))
        except Exception as exc:
            logging.warning('AI 队列处理失败 (%s)', type(exc).__name__)
            delay = 60
        if recognizer.wake.is_set():
            continue
        if delay is None:
            return
        try:
            await asyncio.wait_for(recognizer.wake.wait(), timeout=min(3600, delay))
        except asyncio.TimeoutError:
            pass


def wake_ai_queue():
    recognizer = ai_recognizer()
    recognizer.wake.set()
    if not recognizer.worker or recognizer.worker.done():
        recognizer.worker = asyncio.create_task(ai_queue_worker(recognizer))


async def ai_identify_channel_titles(titles: list[str], image_base: str) -> list[dict | None]:
    state = await asyncio.to_thread(read_phase1_state)
    config = state.get("settings") or {}
    if not config.get("ai_identification_enabled"):
        return [None] * len(titles)
    keys = [normalize_media_name(t) if not classify_channel_resource(t)[0] else "" for t in titles]
    names = {key: clean_channel_title(title) for key, title in zip(keys, titles) if key}
    results = await ai_recognizer().identify(names, clean_channel_title)
    return [results.get(key) for key in keys]


async def ai_identify_channel_title(title: str, image_base: str) -> dict | None:
    return (await ai_identify_channel_titles([title], image_base))[0]


async def match_ai_identified_title(identified: dict[str, Any], image_base: str) -> dict[str, Any] | None:
    title = str(identified.get("title") or "").strip()
    if not title:
        return None
    try:
        payload, _ = await identification_tmdb_request("search/multi", {"query": title, "language": "zh-CN", "include_adult": "false", "page": 1})
    except HTTPException:
        return None
    candidates = normalize_tmdb_results(payload, image_base)
    exact_key = normalize_media_name(title)
    candidates = [item for item in candidates if normalize_media_name(item.get("title") or "") == exact_key]
    year = str(identified.get("year") or "")
    if year:
        year_matches = [item for item in candidates if str(item.get("year") or "") == year]
        if year_matches:
            candidates = year_matches
    if not candidates:
        return None
    evidence_title = title + (f" {year}" if year else "")
    resolved = await resolve_channel_candidates(evidence_title, candidates, image_base)
    if not resolved:
        return None
    reason = f"AI 辅助识别为 {title}" + (f"（{year}）" if year else "")
    if resolved.get("match_status") != "matched":
        reason = f"{resolved.get('match_reason') or '需要确认'}；AI 提供结构化标题证据"
    return {**resolved, "match_reason": reason}


async def verify_ai_hint(hint: dict | None, original: dict, title: str, image_base: str) -> dict:
    if not hint:
        return original
    reason = hint.get("error")
    if not reason:
        try:
            # Explicit release evidence belongs to this group, never to the name-only cache.
            year = explicit_title_year(title) or hint.get("year")
            verified = await match_ai_identified_title({"title": hint["title"], "year": year}, image_base)
            if verified:
                return verified
            reason = "AI 结构化信息未能在 TMDB 验证"
        except (HTTPException, httpx.HTTPError, TypeError, ValueError, KeyError) as exc:
            reason = f"AI 候选 TMDB 验证失败（{type(exc).__name__}）"
    if original.get("match_status") == "needs_confirmation":
        reason = f"{original['match_reason']}；{reason}"
    return {**original, "match_reason": reason}


@app.post("/api/settings/ai-test")
async def test_ai_identification(request: Request):
    require_auth(request)
    answers, _ = await ai_recognizer().dispatch({'probe': ''}, {}, clean_channel_title, probe=True)
    answer = answers['probe']
    if not answer.get('ok'):
        raise HTTPException(status_code=429 if answer.get('deferred') else 400, detail=answer['error'])
    return {"ok": True, "message": "AI 接口连接成功"}


async def match_channel_title(title: str, image_base: str) -> dict[str, Any] | None:
    result = await match_channel_rules(title, image_base)
    if not result:
        return None
    evidence = title_evidence(title)
    result = apply_episode_evidence(result, evidence["episode"])
    if result.get("ai_eligible") or result.get("match_status") == "needs_confirmation":
        hint = await ai_identify_channel_title(title, image_base)
        result = await verify_ai_hint(hint, result, title, image_base)
    return {**apply_episode_evidence(result, evidence["episode"]), "evidence": evidence}


async def match_channel_rules(title: str, image_base: str) -> dict[str, Any] | None:
    """Cache only rules/TMDB outcomes. AI limits, pauses and per-message evidence are separate."""
    search_title = clean_channel_title(title)
    query_key = normalize_media_name(search_title)
    if not query_key:
        return None
    mapping = await asyncio.to_thread(CHANNEL_DB.get_title_tmdb_mapping, search_title)
    if mapping:
        return {"tmdb_id": mapping["tmdb_id"], "media_type": mapping["media_type"], "title": mapping["title"], "year": mapping.get("year") or "", "poster_url": mapping.get("poster_url") or "", "rating": mapping.get("rating"), "match_status": "matched", "match_reason": "已记住的人工版本映射"}
    now = time.monotonic()
    state = await asyncio.to_thread(read_phase1_state)
    settings = state.get("settings") if isinstance(state.get("settings"), dict) else {}
    rules_version = str(settings.get("identification_rules_version") or "1")
    subscription_ids = ",".join(str(int(entry["tmdb_id"])) for entry in subscribed_entries_for_title(title))
    hints = (bool(_ANIMATION_HINT_RE.search(title)), bool(_LIVE_ACTION_HINT_RE.search(title)))
    cache_key = f"series-v2:{query_key}:y{explicit_title_year(title)}:{hints}:sub{subscription_ids}:r{rules_version}"
    cached = _CHANNEL_MATCH_CACHE.get(cache_key)
    if cached and now - cached[0] < 3600:
        return cached[1]
    persistent = await asyncio.to_thread(CHANNEL_DB.get_identification_cache, cache_key, time.time(), rules_version)
    if persistent is not None:
        _CHANNEL_MATCH_CACHE[cache_key] = (now, persistent)
        return persistent
    existing_future = _CHANNEL_MATCH_INFLIGHT.get(cache_key)
    if existing_future is not None and existing_future.done():
        _CHANNEL_MATCH_INFLIGHT.pop(cache_key, None)
        existing_future = None
    if existing_future is not None:
        shared = await existing_future
        return shared
    future = asyncio.get_running_loop().create_future()
    _CHANNEL_MATCH_INFLIGHT[cache_key] = future
    cacheable = True
    try:
        variants = [search_title]
        compact = re.sub(r"[「」『』【】\[\]（）()·・:：,，。!！?？]+", " ", search_title).strip()
        if compact and compact not in variants:
            variants.append(compact)
        # Double-name titles ("明日乐园 末日乐园(2026)"): retry with the first
        # name only. Gated on an explicit year so a same-word music/book post
        # without a year cannot fall into a TV match.
        first_name = search_title.split()[0] if search_title.split() else ""
        if explicit_title_year(title) and first_name and first_name not in variants:
            variants.append(first_name)
        result_map: dict[tuple[str, int], dict[str, Any]] = {}
        candidates: list[dict[str, Any]] = []
        for query in variants:
            payload, _ = await identification_tmdb_request("search/multi", {"query": query, "language": "zh-CN", "include_adult": "false", "page": 1})
            for candidate in normalize_tmdb_results(payload, image_base):
                result_map[(str(candidate.get("media_type") or ""), int(candidate.get("tmdb_id") or 0))] = candidate
            results = list(result_map.values())
            candidates = [candidate for candidate in results if normalize_media_name(candidate["title"]) == query_key]
            if not candidates:
                candidates = [candidate for candidate in results if normalize_media_name(candidate["title"]) in query_key or query_key in normalize_media_name(candidate["title"])]
            if candidates:
                break
        match = await resolve_channel_candidates(title, candidates, image_base)
    except asyncio.CancelledError:
        pending = _CHANNEL_MATCH_INFLIGHT.pop(cache_key, None)
        if pending is not None and not pending.done():
            pending.cancel()
        raise
    except HTTPException as exc:
        cacheable = False
        match = {"match_status":"failed", "match_reason":f"TMDB 请求失败（HTTP {exc.status_code}）"}
    except Exception as exc:
        cacheable = False
        match = {"match_status":"failed", "match_reason":f"TMDB 解析失败（{type(exc).__name__}）"}
    if match is None:
        match = {"match_status": "failed", "match_reason": "TMDB 无结果或未找到候选", "ai_eligible": True}
    if cacheable or match.get("match_status") != "failed":
        _CHANNEL_MATCH_CACHE[cache_key] = (now, match)
    ttl = max(1, int(settings.get("identification_cache_ttl") or 3600))
    if cacheable:
        await asyncio.to_thread(CHANNEL_DB.save_identification_cache, cache_key, match, time.time() + ttl, rules_version)
    shared_future = _CHANNEL_MATCH_INFLIGHT.pop(cache_key, None)
    if shared_future is not None and not shared_future.done():
        shared_future.set_result(match)
    return match


def channel_message_input(item: dict) -> tuple[str, dict]:
    title = str(item.get("title") or "").strip()
    body = str(item.get("text") or "").strip()
    evidence = title_evidence(title)
    query = clean_channel_title(title)
    source = "title"
    if len(normalize_media_name(query)) < 2 or re.search(r"(?i)(?:更新|更至|更到|资源|分享|合集)", query):
        query = clean_channel_title(body)
        source = "text"
        evidence = title_evidence(body, source=source)
        title_meta = title_evidence(title)
        evidence["episode"] = evidence.get("episode") or title_meta.get("episode")
        evidence["season"] = evidence.get("season") or title_meta.get("season")
        evidence["quality"] = title_meta.get("quality") or evidence.get("quality", [])
    raw_for_match = title if source == "title" else query + ((" " + evidence["year"]) if evidence.get("year") else "")
    return raw_for_match if query else "", evidence


async def match_channel_message(item: dict[str, Any], image_base: str, *, priority: int | None = None) -> dict[str, Any] | None:
    if item.get("tmdb_id") or item.get("match_status") == "filtered":
        return item
    state = await asyncio.to_thread(read_phase1_state)
    if not (state.get("settings") or {}).get("tmdb_auto_match_enabled", True):
        return None
    raw_for_match, evidence = channel_message_input(item)
    classification, reason = classify_channel_resource(item.get("title"), item.get("text"))
    if classification or not raw_for_match:
        return {**item, "match_status": classification or "unmatched", "match_reason": reason or "没有可用标题",
                "match_candidates": [], "evidence": evidence}
    if priority is not None and (state.get('settings') or {}).get('ai_identification_enabled'):
        result = await match_channel_rules(raw_for_match, image_base)
        if result:
            result = apply_episode_evidence(result, evidence['episode'])
            if result.get('ai_eligible') or result.get('match_status') == 'needs_confirmation':
                return {**item, **result, 'title': item.get('title'), 'evidence': evidence,
                        'match_status': 'needs_confirmation' if result.get('match_candidates') else 'unmatched',
                        '_ai_ticket': ai_ticket(raw_for_match, result, priority)}
    else:
        result = await match_channel_title(raw_for_match, image_base)
    if result is None:
        result = {"match_status": "failed", "match_reason": "TMDB 无结果或未找到候选"}
    if result.get("match_status") == "failed":
        return {**item, "tmdb_id": None, "match_status":"failed", "match_reason":result.get("match_reason") or "TMDB 识别失败", "match_candidates":[], "evidence":evidence}
    if result.get("match_status") == "needs_confirmation":
        return {**item, "tmdb_id": None, "media_type": "", "matched_title": "", "matched_year": "", "poster_url": "", "match_status": "needs_confirmation", "match_reason": result.get("match_reason") or "版本待确认", "match_candidates": result.get("match_candidates") or [], "evidence": evidence}
    await asyncio.to_thread(CHANNEL_DB.save_tmdb_name_cache, result["media_type"], int(result["tmdb_id"]), result["title"], result.get("year") or "")
    return {**item, "tmdb_id": result["tmdb_id"], "media_type": result["media_type"], "poster_url": result.get("poster_url") or "", "rating": result.get("rating"), "matched_title": result["title"], "matched_year": result.get("year") or "", "match_status": "matched", "match_reason": result.get("match_reason") or "", "match_candidates": [], "evidence": evidence}


_IDENTIFICATION_JOB_LOCK = asyncio.Lock()
_IDENTIFICATION_JOB_ID = 0
_IDENTIFICATION_ACTIVE = False


def identification_snapshot() -> dict[str, Any]:
    job = CHANNEL_DB.get_identification_job() or {}
    if not job:
        job = {"status":"idle","total":0,"completed":0,"queued":0,"running":0,"matched":0,"needs_confirmation":0,"failed":0,"peak_queued":0,"peak_workers":0,"peak_batch":0,"stage":"","last_error":""}
    usage = ai_usage_snapshot()
    return {**job, 'ai_waiting': usage['waiting'], 'ai_usage': usage}


def identification_priority(row: dict, subscribed: bool, cutoff: float) -> int:
    if subscribed:
        return 0
    try:
        sent = datetime.fromisoformat(str(row.get("date") or "").replace("Z", "+00:00"))
        if (sent if sent.tzinfo else sent.replace(tzinfo=timezone.utc)).timestamp() >= cutoff:
            return 1
    except (ValueError, OverflowError):
        pass
    return 3 if row.get("match_status") == "failed" else 2


async def backfill_unmatched_channel_messages(retry_failed: bool = False) -> None:
    global _IDENTIFICATION_JOB_ID, _IDENTIFICATION_ACTIVE
    async with _IDENTIFICATION_JOB_LOCK:
        prior = await asyncio.to_thread(identification_snapshot)
        if _IDENTIFICATION_ACTIVE:
            return
        if prior.get('status') == 'waiting' and not retry_failed:
            wake_ai_queue()
            return
        if prior.get("status") in {"queued", "running"}:
            prior.pop("ai_count", None)
            prior = {**prior, "status":"failed", "stage":"interrupted", "last_error":"识别进程中断，可从未完成消息继续"}
            await asyncio.to_thread(CHANNEL_DB.save_identification_job, prior)
        _IDENTIFICATION_ACTIVE = True
        settings = await get_settings_data()
        if not settings.get("tmdb_auto_match_enabled", True):
            paused = {"job_id": prior.get("job_id") or "", "status":"paused","total":0,"completed":0,"queued":0,"running":0,"matched":0,"needs_confirmation":0,"failed":0,"peak_queued":0,"peak_workers":0,"peak_batch":0,"stage":"paused","last_error":"TMDB 自动匹配已暂停"}
            await asyncio.to_thread(CHANNEL_DB.save_identification_job, paused)
            _IDENTIFICATION_ACTIVE = False
            return
        batch_size = max(1, min(int(settings.get("identification_batch_size") or 100), 1000))
        workers = max(1, min(int(settings.get("identification_workers") or 2), 8))
        queue_cap = max(1, min(int(settings.get("identification_queue_size") or 100), batch_size))
        try:
            env = await read_horizon_env()
            image_base = (env.get("ENV_TMDB_IMAGE_BASE_URL") or "https://image.tmdb.org/t/p").strip()
        except HTTPException:
            image_base = "https://image.tmdb.org/t/p"
        ai_enabled = bool(settings.get("ai_identification_enabled"))
        pending = await asyncio.to_thread(CHANNEL_DB.count_unmatched_identification, retry_failed, ai_enabled)
        # Only carry outcomes excluded from this scan (AI also rechecks confirmations).
        resumed = not retry_failed and prior.get("status") == "failed" and prior.get("stage") == "interrupted"
        carried = {
            key: int(prior.get(key) or 0) if resumed and not (ai_enabled and key == "needs_confirmation") else 0
            for key in ("matched", "needs_confirmation", "filtered")
        }
        completed = sum(carried.values())
        job = {
            "job_id": prior.get("job_id") or "", "status": "completed", **carried,
            "total": pending + completed, "completed": completed, "queued": min(pending, queue_cap),
            "running": 0, "failed": 0, "peak_queued": min(pending, queue_cap), "peak_workers": 0,
            "peak_batch": 0, "stage": "complete", "last_error": "",
        }
        if not pending and not (resumed and prior.get('ai_waiting')):
            if prior.get('ai_waiting'):
                wake_ai_queue()
                _IDENTIFICATION_ACTIVE = False
                return
            await asyncio.to_thread(CHANNEL_DB.save_identification_job, job)
            _IDENTIFICATION_ACTIVE = False
            return
        _IDENTIFICATION_JOB_ID += 1
        job.update(job_id=f"ident-{time.time_ns()}-{_IDENTIFICATION_JOB_ID}", retry_failed=retry_failed, status="running", stage="tmdb")
        if resumed:
            job['ai_count'] = await asyncio.to_thread(CHANNEL_DB.resume_ai, prior.get('job_id'), job['job_id'])
            job['total'] += job['ai_count']
        await asyncio.to_thread(CHANNEL_DB.save_identification_job, job)
        semaphore = asyncio.Semaphore(workers)
        active = 0

        async def finish(refs: list[dict], result: dict) -> None:
            outcome = result.get('match_status') or 'unmatched'
            reason = result.get('match_reason') or ''
            if outcome == 'matched':
                await asyncio.to_thread(CHANNEL_DB.save_tmdb_name_cache, result['media_type'], result['tmdb_id'],
                                        result['title'], result.get('year') or '')
            if outcome == 'failed':
                # A retry must not erase previously verified suggestions on provider failure.
                retained = [ref for ref in refs if ref['match_status'] == 'needs_confirmation']
                refs = [ref for ref in refs if ref['match_status'] != 'needs_confirmation']
                job['needs_confirmation'] += len(retained)
                job['completed'] += len(retained)
                job['stage'] = 'AI' if 'AI' in reason else 'TMDB'
                job['last_error'] = reason
            try:
                await asyncio.to_thread(CHANNEL_DB.update_identification_result, refs, result, reason, outcome)
            except sqlite3.Error as exc:
                outcome = 'failed'
                job['stage'] = '数据库/SQLite 写入'
                job['last_error'] = f'数据库写入失败（{type(exc).__name__}）'
                await asyncio.to_thread(CHANNEL_DB.update_identification_result, refs, None, job['last_error'], outcome)
            job['completed'] += len(refs)
            if outcome in {'matched', 'needs_confirmation', 'filtered', 'failed'}:
                job[outcome] += len(refs)
            job['queued'] = min(queue_cap, max(0, job['total'] - job['completed'] - job['running']))
            await asyncio.to_thread(CHANNEL_DB.save_identification_job, job.copy())

        async def apply_group(refs: list[dict], result: dict, allow_ai: bool) -> list[dict]:
            # Episode bounds may resolve just some of the episodes of an ambiguous show.
            by_episode = {}
            for ref in refs:
                episode = ref['episode'] if result.get('check_episode') else None
                by_episode.setdefault(episode, []).append(ref)
            remaining = []
            for episode, members in by_episode.items():
                resolved = apply_episode_evidence(result, episode)
                if allow_ai and (resolved.get('ai_eligible') or resolved.get('match_status') == 'needs_confirmation'):
                    remaining.extend(members)
                else:
                    await finish(members, resolved)
            return remaining

        async def inspect(group: dict):
            nonlocal active
            async with semaphore:
                active += 1
                job.update(running=active, peak_workers=max(job['peak_workers'], active))
                try:
                    await asyncio.to_thread(CHANNEL_DB.save_identification_job, job.copy())
                    raw = group['raw']
                    if group['reason']:
                        result = {'match_status': 'filtered', 'match_reason': group['reason']}
                    else:
                        result = await match_channel_rules(raw, image_base) if raw else None
                        if not result:
                            result = {'match_status': 'unmatched', 'match_reason': '没有可用标题'}
                    unresolved = await apply_group(group['refs'], result, ai_enabled)
                    if unresolved:
                        rank = group['priority']
                        return unresolved, ai_ticket(raw, result, 0 if rank == 0 else rank + 1)
                finally:
                    active -= 1
                    job['running'] = active

        try:
            cursor = None
            state = await asyncio.to_thread(read_phase1_state)
            subscriptions = {normalize_media_name(x['title']) for x in canonical_subscription_entries(state)
                             if x.get('tmdb_id')}
            cutoff = time.time() - 7 * 86400
            await asyncio.to_thread(CHANNEL_DB.stage_scan, [], True)
            while True:
                page = await asyncio.to_thread(CHANNEL_DB.unmatched_identification_page, batch_size, cursor,
                                               retry_failed, include_confirmation=ai_enabled)
                if not page:
                    break
                last = page[-1]
                cursor = (str(last.get('date') or ''), last['channel_id'], last['message_id'])
                job['peak_batch'] = max(job['peak_batch'], len(page))
                ranks = []
                for row in page:
                    rank = 0
                    if ai_enabled:
                        name = normalize_media_name(channel_message_input(row)[0])
                        rank = identification_priority(row, name in subscriptions, cutoff)
                    ranks.append((row['channel_id'], row['message_id'], rank))
                await asyncio.to_thread(CHANNEL_DB.stage_scan, ranks)

            after = (-1, 0)
            while page := await asyncio.to_thread(CHANNEL_DB.scan_page, batch_size, after):
                after = (page[-1]['priority'], page[-1]['seq'])
                grouped = {}
                for row in page:
                    raw, evidence = channel_message_input(row)
                    _, reason = classify_channel_resource(row['title'], row['text'])
                    key = (normalize_media_name(raw), evidence['year'], bool(_ANIMATION_HINT_RE.search(raw)),
                           bool(_LIVE_ACTION_HINT_RE.search(raw)), reason)
                    group = grouped.setdefault(key, {'raw': raw, 'reason': reason, 'refs': [], 'priority': row['priority']})
                    group['refs'].append({k: row[k] for k in ('channel_id', 'message_id', 'match_status')} |
                                         {'episode': evidence['episode'], 'season': evidence['season']})
                groups = list(grouped.values())
                for offset in range(0, len(groups), queue_cap):
                    chunk = groups[offset:offset + queue_cap]
                    results = await asyncio.gather(*(inspect(group) for group in chunk))
                    entries = [r for r in results if r]
                    if entries:
                        job['ai_count'] = job.get('ai_count', 0) + sum(len(refs) for refs, _ in entries)
                        await asyncio.to_thread(CHANNEL_DB.enqueue_ai, entries, job.copy())
                        wake_ai_queue()
            await asyncio.to_thread(CHANNEL_DB.stage_scan, [], True)
            if job.get('ai_count'):
                job['stage'] = 'AI'
                await asyncio.to_thread(CHANNEL_DB.save_identification_job, job.copy())
                await drain_ai_queue(flush=True)
            job["queued"] = 0
            job["running"] = 0
            job["status"] = "failed" if job["failed"] and not job["matched"] and not job["needs_confirmation"] else "completed"
            job["stage"] = job.get("stage") if job["status"] == "failed" else "complete"
            if job.get('ai_count'):
                job.update(status='waiting', stage='AI')
                wake_ai_queue()
            await asyncio.to_thread(CHANNEL_DB.save_identification_job, job)
            _IDENTIFICATION_ACTIVE = False
        except asyncio.CancelledError:
            _IDENTIFICATION_ACTIVE = False
            job["status"] = "failed"
            job["queued"] = 0
            job["running"] = 0
            job["stage"] = "interrupted"
            job["last_error"] = "识别任务中断，可再次触发继续处理"
            await asyncio.to_thread(CHANNEL_DB.save_identification_job, job)
            raise
        except Exception as exc:
            _IDENTIFICATION_ACTIVE = False
            job["status"] = "failed"
            job["queued"] = 0
            job["running"] = 0
            job["stage"] = "数据库/队列"
            job["last_error"] = f"识别队列处理失败（{type(exc).__name__}）"
            await asyncio.to_thread(CHANNEL_DB.save_identification_job, job)


_unmatched_tmdb_last_started = 0.0


def ensure_unmatched_tmdb_backfill() -> None:
    global _unmatched_tmdb_task, _unmatched_tmdb_last_started
    now = time.monotonic()
    if (_unmatched_tmdb_task is None or _unmatched_tmdb_task.done()) and now - _unmatched_tmdb_last_started >= 3600:
        _unmatched_tmdb_last_started = now
        _unmatched_tmdb_task = asyncio.create_task(backfill_unmatched_channel_messages())


@app.get("/api/channel-identification")
async def channel_identification_status(request: Request):
    require_auth(request)
    return await asyncio.to_thread(identification_snapshot)


@app.post("/api/channel-identification")
async def channel_identification_submit(request: Request):
    global _IDENTIFICATION_ACTIVE
    require_auth(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="识别请求内容不正确")
    settings = await get_settings_data()
    if not settings.get("tmdb_auto_match_enabled", True):
        if _IDENTIFICATION_ACTIVE or _IDENTIFICATION_JOB_LOCK.locked():
            return await asyncio.to_thread(identification_snapshot)
        await backfill_unmatched_channel_messages()
        return await asyncio.to_thread(identification_snapshot)
    channel_id, message_id = str(body.get("channel_id") or ""), body.get("message_id")
    if channel_id or message_id is not None:
        if not channel_id or isinstance(message_id, bool) or not isinstance(message_id, int) or message_id <= 0:
            raise HTTPException(status_code=400, detail="缺少或错误的频道消息标识")
        row = await asyncio.to_thread(CHANNEL_DB.get_message, channel_id, message_id)
        if not row:
            raise HTTPException(status_code=404, detail="找不到对应的频道消息")
        if _IDENTIFICATION_ACTIVE or _IDENTIFICATION_JOB_LOCK.locked():
            return await asyncio.to_thread(identification_snapshot)
        job_id = f"single-{channel_id}-{message_id}-{time.time_ns()}"
        single_job = {"job_id":job_id,"status":"running","total":1,"completed":0,"queued":0,"running":1,"matched":0,"needs_confirmation":0,"failed":0,"peak_queued":1,"peak_workers":1,"peak_batch":1,"stage":"tmdb","last_error":""}
        async with _IDENTIFICATION_JOB_LOCK:
            if _IDENTIFICATION_ACTIVE:
                return await asyncio.to_thread(identification_snapshot)
            _IDENTIFICATION_ACTIVE = True
            await asyncio.to_thread(CHANNEL_DB.save_identification_job, single_job)
        async def single():
            global _IDENTIFICATION_ACTIVE
            try:
                env = await read_horizon_env()
                result = await match_channel_message(row, env.get("ENV_TMDB_IMAGE_BASE_URL") or "https://image.tmdb.org/t/p", priority=-1)
                if result and result.get('_ai_ticket'):
                    single_job.update(status='waiting', running=0, stage='AI', ai_count=1)
                    ref = {**row, 'episode': result['evidence']['episode']}
                    await asyncio.to_thread(CHANNEL_DB.enqueue_ai, [([ref], result['_ai_ticket'])], single_job)
                    wake_ai_queue()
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
                    CHANNEL_DB.update_identification_result, [{"channel_id": channel_id, "message_id": message_id}],
                    result, (result or {}).get("match_reason") or "识别没有结果",
                    (result or {}).get("match_status") or "unmatched", final_job=single_job,
                )
            except Exception as exc:
                single_job.update({"status":"failed","completed":1,"running":0,"failed":1,"stage":"识别","last_error":f"识别失败（{type(exc).__name__}）"})
                await asyncio.to_thread(CHANNEL_DB.save_identification_job, single_job)
            finally:
                _IDENTIFICATION_ACTIVE = False
        asyncio.create_task(single())
        return single_job
    prior = await asyncio.to_thread(identification_snapshot)
    if _IDENTIFICATION_ACTIVE or prior.get('status') == 'waiting':
        return prior
    task = asyncio.create_task(backfill_unmatched_channel_messages(bool(body.get("retry_failed"))))
    current = prior
    for _ in range(100):
        await asyncio.sleep(0.01)
        current = await asyncio.to_thread(identification_snapshot)
        if task.done() or current.get("status") in {"queued", "running", "paused"}:
            break
    if task.done():
        await task
        current = await asyncio.to_thread(identification_snapshot)
    return current


@app.get("/api/channel-messages")
async def channel_messages(request: Request, channel_id: str = "all", page: int = 1, page_size: int = 20, q: str = "", tab: str = "matched", status: str = ""):
    require_auth(request)
    channels_data = await get_channels_data()
    if not channel_id:
        channel_id = "all"
    if channel_id != "all" and channel_id not in channels_data:
        return {"channel_id": channel_id, "tab": tab, "items": [], "total": 0, "page": page, "page_size": page_size, "pages": 0, "sync": {}, "counts": {}, "overview": {}}
    ensure_channel_db_sync(list(channels_data.keys()))
    channel_ids = list(channels_data.keys()) if channel_id == "all" else [channel_id]
    settings = await get_settings_data()
    _, subscriptions = await load_canonical_subscriptions(settings)
    subscribed_ids = {int(e.get("tmdb_id") or 0) for e in subscriptions if int(e.get("tmdb_id") or 0) > 0}
    phase_state = await asyncio.to_thread(read_phase1_state)
    ignored_keys = {str(x) for x in phase_state.get("ignored", [])}
    # 今日按 Asia/Shanghai 切日,消息 date 是 UTC isoformat。
    now_shanghai = datetime.now(timezone(timedelta(hours=8)))
    today_start = now_shanghai.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
    result = await asyncio.to_thread(
        CHANNEL_DB.list_channel_page, channel_ids, tab, page, page_size, q,
        subscribed_ids, ignored_keys, today_start, status,
    )
    syncs = [await asyncio.to_thread(CHANNEL_DB.get_sync, cid) for cid in channel_ids]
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
        "auto_transfer": auto_transfer_enabled(phase_state),
        "interval_seconds": 300,
        "last_check_at": last_check or None,
        "today": result.get("today") or {},
    }
    if any(item.get('ai_waiting') for item in result['items']):
        reason = (await asyncio.to_thread(ai_usage_snapshot))['paused_reason'] or '正在识别'
        for item in result['items']:
            if item.get('ai_waiting'):
                item['match_reason'] = f'AI 等待重试 · {reason}'
    return {"channel_id": channel_id, "tab": tab, "items": result["items"], "total": total,
            "page": max(1, page), "page_size": size, "pages": (total + size - 1) // size,
            "sync": sync, "counts": result.get("counts") or {}, "overview": overview}


_CHANNEL_CHECK_TASK: asyncio.Task | None = None


async def _channel_immediate_check() -> None:
    settings = await get_settings_data()
    channel_ids = parse_channel_list(settings.get("monitor_channels"))
    if not channel_ids:
        return
    cursors = {cid: int(CHANNEL_DB.get_sync(cid).get("newest_message_id") or 0) for cid in channel_ids}
    await sync_channel_database(channel_ids)
    state = await asyncio.to_thread(read_phase1_state)
    if auto_transfer_enabled(state):
        rows: list[dict[str, Any]] = []
        for cid, cursor in cursors.items():
            rows.extend(await asyncio.to_thread(CHANNEL_DB.list_messages_after, cid, cursor, 200))
        await auto_transfer_channel_rows(rows)


@app.post("/api/channel-monitor/check")
async def channel_monitor_check(request: Request):
    require_auth(request)
    global _CHANNEL_CHECK_TASK
    if _CHANNEL_CHECK_TASK is not None and not _CHANNEL_CHECK_TASK.done():
        return {"ok": True, "status": "running", "message": "正在检查频道"}
    _CHANNEL_CHECK_TASK = asyncio.create_task(_channel_immediate_check())
    return {"ok": True, "status": "started", "message": "已开始检查频道"}


@app.get("/rss.xml")
async def rss_feed(channel: str = "", type: str = "quark", limit: int = 100):
    import xml.etree.ElementTree as ET
    link_type = "quark" if type == "quark" else None
    settings = await get_settings_data()
    active_channels = parse_channel_list(settings.get("monitor_channels"))
    if channel and channel not in active_channels:
        rows = []
    else:
        selected_channels = [channel] if channel else active_channels
        rows = []
        for selected in selected_channels:
            rows.extend(await asyncio.to_thread(CHANNEL_DB.list_recent, selected, limit, link_type))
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


def read_phase1_state() -> dict[str, Any]:
    try:
        raw = json.loads(PHASE1_STATE_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {"ignored": [], "matches": {}}


def write_phase1_state(data: dict[str, Any]) -> None:
    PHASE1_STATE_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    import secrets as _secrets
    temporary = PHASE1_STATE_FILE.with_name(f".{PHASE1_STATE_FILE.name}.{os.getpid()}.{_secrets.token_hex(6)}.tmp")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, PHASE1_STATE_FILE)
        os.chmod(PHASE1_STATE_FILE, 0o600)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def transfer_match_candidates(payload: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(payload, list):
        for value in payload: found.extend(transfer_match_candidates(value))
    elif isinstance(payload, dict):
        if any(key in payload for key in ("status", "state", "error", "error_message", "planned_name", "name", "url", "link", "gopeed_task_id")):
            found.append(payload)
        for key, value in payload.items():
            if isinstance(value, (dict, list)) and key not in {"params", "settings"}:
                found.extend(transfer_match_candidates(value))
    return found


def transfer_candidate_matches(item: dict[str, Any], request_data: dict[str, Any]) -> bool:
    url = str(request_data.get("url") or "").strip()
    title = normalize_media_name(str(request_data.get("title") or ""))
    values = [str(value) for value in item.values() if isinstance(value, (str, int, float))]
    if url and any(url in value or value in url for value in values if value):
        return True
    return bool(title and any(title in normalize_media_name(value) for value in values if value))


INVALID_SHARE_RE = re.compile(r"(?:404|not found|link.{0,12}(?:invalid|expired)|invalid.{0,12}(?:link|share)|expired.{0,12}(?:link|share)|分享.{0,8}(?:失效|无效|不存在)|链接.{0,8}(?:失效|无效|不存在))", re.IGNORECASE)


async def inspect_transfer_request(request_data: dict[str, Any]) -> dict[str, Any]:
    return {"status": str(request_data.get("status") or "processing"), "message": str(request_data.get("message") or "正在处理")}


@app.get("/api/channel-transfers/{request_id}")
async def channel_transfer_status(request: Request, request_id: str):
    require_auth(request)
    transfer = await asyncio.to_thread(CHANNEL_DB.get_transfer_request, request_id)
    if not transfer:
        raise HTTPException(status_code=404, detail="找不到转存请求")
    observed = await inspect_transfer_request(transfer)
    return {"request_id": request_id, **observed}


@app.post("/api/channel-actions")
async def channel_actions(request: Request, background: BackgroundTasks):
    require_auth(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="操作内容不正确")
    channel_id = str(body.get("channel_id") or "")
    message_id = str(body.get("message_id") or "")
    action = str(body.get("action") or "")
    if not channel_id or not message_id:
        raise HTTPException(status_code=400, detail="缺少频道消息标识")
    state = await asyncio.to_thread(read_phase1_state)
    key = f"{channel_id}:{message_id}"
    if action == "invalidate":
        deleted = await asyncio.to_thread(CHANNEL_DB.delete_message, channel_id, int(message_id))
        return {"ok": True, "action": action, "deleted": deleted}
    if action == "transfer":
        message = await asyncio.to_thread(CHANNEL_DB.get_message, channel_id, int(message_id))
        if not message:
            raise HTTPException(status_code=404, detail="找不到对应的频道消息")
        if message.get("match_status") == "needs_confirmation" or not message.get("tmdb_id"):
            requested = await asyncio.to_thread(CHANNEL_DB.request_manual_transfer_confirmation, channel_id, int(message_id))
            if not requested:
                raise HTTPException(status_code=409, detail="该频道消息未订阅且没有可确认的同名版本")
            return {"ok": True, "action": action, "title": str(message.get("title") or ""), "queued": True, "status": "waiting", "message": "已加入待确认任务，选择 TMDB 版本后才会下载"}
        title = str(message.get("matched_title") or body.get("title") or message.get("title") or "").strip()
        url = str(message.get("link") or "").strip()
        if not title or not url:
            raise HTTPException(status_code=400, detail="频道消息缺少 TMDB 标题或分享链接")
        subscribed_versions = subscribed_entries_for_title(title)
        message_tmdb_id = int(message.get("tmdb_id") or 0)
        matching_subscriptions = [entry for entry in subscribed_versions if int(entry.get("tmdb_id") or 0) == message_tmdb_id]
        if len(subscribed_versions) == 1 and message_tmdb_id != int(subscribed_versions[0].get("tmdb_id") or 0):
            subscribed = subscribed_versions[0]
            selected = await candidate_from_tmdb_id(int(subscribed["tmdb_id"]), str(subscribed.get("media_type") or ""), "https://image.tmdb.org/t/p")
            if not selected:
                raise HTTPException(status_code=503, detail="无法读取订阅指定的 TMDB 版本，请稍后重试")
            message_tmdb_id = int(selected["tmdb_id"])
            title = str(selected["title"])
            message["matched_year"] = selected.get("year") or message.get("matched_year") or ""
        elif subscribed_versions and not matching_subscriptions:
            raise HTTPException(status_code=409, detail="该剧名的订阅 TMDB 版本与频道匹配结果不同，请先确认版本")
        async with _SETTINGS_LOCK:
            current = await get_settings_data()
            subscription_state, entries = await load_canonical_subscriptions(current)
            tmdb_id = message_tmdb_id
            if tmdb_id > 0:
                already_present = any(int(entry.get("tmdb_id") or 0) == tmdb_id for entry in entries)
            else:
                already_present = any(normalize_subscription_title(entry["title"]) == normalize_subscription_title(title) for entry in entries)
            if not already_present:
                entries.append({"title": title, "tmdb_id": tmdb_id or None, "media_type": message.get("media_type")})
            await save_canonical_subscriptions(subscription_state, entries, current)
        # Gopeed share resolving routinely takes 30-60s (and longer on a
        # deadline retry). Holding the HTTP request open for it is what made
        # manual transfers die as "请求失败" while Gopeed itself was fine:
        # resolve + enqueue in the background and answer immediately.
        inflight_key = f"{url}|{tmdb_id}"
        if inflight_key not in _TRANSFER_INFLIGHT:
            _TRANSFER_INFLIGHT.add(inflight_key)

            async def _run_transfer() -> None:
                try:
                    if "pan.quark.cn/s/" in url and await asyncio.to_thread(check_quark_link, url, str(message.get("extract_code") or "")) is False:
                        await asyncio.to_thread(CHANNEL_DB.mark_link_invalid, channel_id, int(message_id))
                        logging.warning("频道转存夸克分享已失效 title=%s channel_id=%s message_id=%s", title, channel_id, message_id)
                        return
                    await create_media_transfer_task(
                        source_url=url, title=title, tmdb_id=tmdb_id, media_type=str(message.get("media_type") or ""),
                        year=str(message.get("matched_year") or ""), season=parse_title_season(str(message.get("title") or "")),
                        channel_id=channel_id, message_id=int(message_id), source="telegram",
                    )
                except Exception as exc:
                    logging.warning("频道转存后台处理失败 title=%s channel=%s channel_id=%s message_id=%s error=%s", title, CHANNEL_DB.channel_label(channel_id), channel_id, message_id, getattr(exc, "detail", type(exc).__name__))
                finally:
                    _TRANSFER_INFLIGHT.discard(inflight_key)

            background.add_task(_run_transfer)
        return {"ok": True, "action": action, "title": title, "subscribed": True, "queued": True, "status": "queued", "message": "已加入转存队列，正在解析分享，稍后在任务页看进度"}
    if action not in {"ignore", "rematch"}:
        raise HTTPException(status_code=400, detail="不支持的频道消息操作")
    existing_message = await asyncio.to_thread(CHANNEL_DB.get_message, channel_id, int(message_id))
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
        candidate = await candidate_from_tmdb_id(tmdb_id, media_type, "https://image.tmdb.org/t/p")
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
        row = await asyncio.to_thread(CHANNEL_DB.get_message, channel_id, int(message_id))
        if row:
            canonical_name = clean_channel_title(str(row.get("title") or ""))
            await asyncio.to_thread(CHANNEL_DB.save_title_tmdb_mapping, canonical_name, matched)
            await asyncio.to_thread(CHANNEL_DB.apply_manual_match, channel_id, int(message_id), matched)
            await asyncio.to_thread(CHANNEL_DB.save_tmdb_name_cache, media_type, tmdb_id, title, str(candidate.get("year") or ""))
    await asyncio.to_thread(write_phase1_state, state)
    if action == "rematch" and verified_tmdb_detail and auto_transfer_enabled(state):
        bound_row = await asyncio.to_thread(CHANNEL_DB.get_message, channel_id, int(message_id))
        if bound_row and str(bound_row.get("link_status") or "") == "ok":
            queued = await auto_transfer_channel_rows([bound_row])
            if queued:
                return {"ok": True, "action": action, "queued": True, "status": "queued", "message": "已加入转存队列，正在解析分享，稍后在任务页看进度"}
    return {"ok": True, "action": action}


@app.get("/api/media-resources/{media_id}")
async def media_resources(request: Request, media_id: int, title: str = "", media_type: str = ""):
    require_auth(request)
    channels_data = await get_channels_data()
    rows = await asyncio.to_thread(CHANNEL_DB.resources_for_tmdb, media_id)
    if not rows:
        search_title = str(title or "").strip()
        lookup_types = [media_type] if media_type in {"movie", "tv"} else ["tv", "movie"]
        if not search_title:
            for lookup_type in lookup_types:
                try:
                    detail, _ = await tmdb_request(f"{lookup_type}/{media_id}", {"language": "zh-CN"})
                    search_title = str((detail.get("name") if lookup_type == "tv" else detail.get("title")) or "").strip()
                    if search_title: break
                except HTTPException:
                    continue
        if search_title:
            fuzzy = await asyncio.to_thread(CHANNEL_DB.search_resource_groups, search_title, None, None, 500, True)
            exact_name = normalize_media_name(search_title)
            rows = [item for group in fuzzy for item in group["items"] if normalize_media_name(item.get("matched_title") or item.get("title") or "") == exact_name or normalize_media_name(item.get("title") or "") == exact_name]
    phase_state = await asyncio.to_thread(read_phase1_state)
    overrides = phase_state.get("matches", {})
    ignored = set(str(x) for x in phase_state.get("ignored", []))
    quark_rows = [m for m in rows if m.get("link_type") == "quark"]
    validity = {}
    uncached = []
    for message in quark_rows:
        valid = peek_quark_link(str(message.get("link") or ""))
        validity[f"{message.get('channel_id')}:{message.get('message_id')}"] = valid
        if valid is None:
            uncached.append(message)
        elif valid is False:
            await asyncio.to_thread(CHANNEL_DB.mark_link_invalid, str(message.get("channel_id")), int(message.get("message_id")))
    if uncached:
        by_link = {str(m.get("link") or ""): m for m in uncached}
        def _mark_dead(url: str) -> None:
            message = by_link.get(url)
            if message:
                CHANNEL_DB.mark_link_invalid(str(message.get("channel_id")), int(message.get("message_id")))
        asyncio.create_task(validate_quark_links_background(
            [(str(m.get("link") or ""), str(m.get("extract_code") or "")) for m in uncached], _mark_dead))
    resources = []
    for message in rows:
        if validity.get(f"{message.get('channel_id')}:{message.get('message_id')}") is False:
            continue
        key = f"{message.get('channel_id')}:{message.get('message_id')}"
        if key in ignored:
            continue
        provider = "夸克" if message.get("link_type") == "quark" else supported_share_url(message.get("link") or "")
        if not provider:
            continue
        resource = {**message, **(overrides.get(key) or {})}
        channel = channels_data.get(str(message.get("channel_id"))) or {}
        resources.append({**resource, "channel_title": channel.get("title") or resource.get("channel_title") or message.get("channel_id"), "publisher": channel.get("username") or channel.get("title") or message.get("channel_id"), "clouds": [provider], "provider": provider, "price_label": "未标注", "unlocked_count": None, "episode_range": "未识别", "size": message.get("size")})
    return {"items": resources}


@app.get("/api/rankings")
async def rankings(request: Request):
    """榜单直连 TMDB。"""
    require_auth(request)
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
            payload, image_base = await tmdb_request(path, {"language": "zh-CN", "page": 1})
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
                "poster_url": tmdb_image_url(raw.get("poster_path"), image_base),
                "rating": raw.get("vote_average"),
            })
        if items:
            out_views.append({"id": view_id, "label": label, "total": len(items), "items": items})
    sources = [{"id": "tmdb", "label": "TMDB 趋势", "views": out_views}] if out_views else []
    return {"sources": sources, "error": None if sources else "TMDB 榜单暂时不可用"}


@app.get("/api/diagnostics")
async def diagnostics(request: Request):
    require_auth(request)
    handles = {"media": _TASK_WORKER, "download_scheduler": _DOWNLOAD_SCHEDULER_WORKER, "channels": _CHANNEL_AUTO_WORKER, "ttd": _TTD_SYNC_WORKER}
    return {
        "revision": APP_REVISION,
        "sampled_at": datetime.now(timezone.utc).isoformat(),
        "workers": {
            key: {**operation.snapshot(), "running": handles[key] is not None and not handles[key].done()}
            for key, operation in WORKERS.items()
        },
        "dependencies": {key: operation.snapshot() for key, operation in DEPENDENCIES.items()},
        "tasks": await asyncio.to_thread(CHANNEL_DB.active_task_summary),
        "ai_usage": await asyncio.to_thread(ai_usage_snapshot),
    }


@app.get("/api/health")
async def health():
    return {"ok": True}


DIST = BASE_DIR / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    async def spa(path: str):
        dist_root = DIST.resolve()
        candidate = (dist_root / path).resolve()
        try:
            candidate.relative_to(dist_root)
        except ValueError:
            raise HTTPException(status_code=404, detail="找不到页面")
        if path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(dist_root / "index.html")
