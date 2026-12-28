"""夸克分享链接有效性校验：调分享 token 接口，404 即失效。

结果缓存：有效 6 小时、失效 24 小时；网络错误返回 None（未知，不误杀）。
"""
from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import urllib.error
import urllib.request

_CACHE: dict[str, tuple[float, bool]] = {}
_LOCK = threading.Lock()
_PAUSED_UNTIL = 0.0
_SEMAPHORE = asyncio.Semaphore(8)


def _pwd_id(url: str) -> str:
    match = re.search(r"pan\.quark\.cn/s/([A-Za-z0-9]+)", str(url or ""))
    return match.group(1) if match else ""


def check_quark_link(url: str, password: str = "") -> bool | None:
    pwd_id = _pwd_id(url)
    if not pwd_id:
        return None
    now = time.time()
    with _LOCK:
        if now < _PAUSED_UNTIL:
            return None
        cached = _CACHE.get(pwd_id)
        if cached and cached[0] > now:
            return cached[1]
    body = json.dumps({"pwd_id": pwd_id, "passcode": password or ""}).encode()
    request = urllib.request.Request(
        "https://drive-pc.quark.cn/1/clouddrive/share/sharepage/token?pr=ucpro&fr=pc",
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=6) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
        valid = payload.get("code") == 0 and bool((payload.get("data") or {}).get("stoken"))
        # 提取码错误说明分享还在，只是密码不对
        if not valid and "提取码" in str(payload.get("message") or ""):
            valid = True
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            # 被限流就停 10 分钟，不跟夸克硬刚
            global _PAUSED_UNTIL
            with _LOCK:
                _PAUSED_UNTIL = time.time() + 600
            return None
        if exc.code != 404:
            return None
        valid = False
    except Exception:
        return None
    with _LOCK:
        _CACHE[pwd_id] = (now + (6 * 3600 if valid else 24 * 3600), valid)
    return valid


async def check_quark_links(pairs: list[tuple[str, str]]) -> list[bool | None]:
    async def one(url: str, password: str) -> bool | None:
        async with _SEMAPHORE:
            return await asyncio.to_thread(check_quark_link, url, password)
    return await asyncio.gather(*(one(url, password) for url, password in pairs))


def peek_quark_link(url: str) -> bool | None:
    """只查缓存，不发请求。"""
    pwd_id = _pwd_id(url)
    if not pwd_id:
        return None
    with _LOCK:
        cached = _CACHE.get(pwd_id)
    return cached[1] if cached and cached[0] > time.time() else None


async def validate_quark_links_background(pairs, on_dead=None) -> None:
    results = await check_quark_links(pairs)
    if on_dead:
        for (url, _), valid in zip(pairs, results):
            if valid is False:
                on_dead(url)
