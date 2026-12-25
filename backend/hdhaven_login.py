"""hdhaven 账号密码自动登录（移植自 CSX 的 hdhaven 实现）。

hdhaven 登录强制 Cloudflare Turnstile 人机验证，账号密码无法直接程序登录。
这里照 CSX 的做法：cloakbrowser 常驻浏览器会话把本地 Turnstile 挂载页注入
hdhaven.com/login，渲染官方组件求一次性 token，再 POST /api/auth/login
换 hdh_session cookie。

为什么登录放在 horizon 侧而不是 TTD 插件里：冷启动浏览器 + 求解 token
可能超过 TTD 插件单站 15 秒查询时限。horizon 侧完成登录并缓存 cookie，
插件只取 cookie；缓存未命中时登录在后台继续，插件先报「正在自动登录」，
稍后重试即命中缓存。

只供内网（TTD 插件）调用，接口层做来源限制，见 main.py。

实测（2026-12-25）：license key 已填（.env 的 CLOAKBROWSER_LICENSE_KEY），
新版 pro 二进制（Chromium 159）能下载运行，但 bero 直连、mihomo WARP
出口（HDHAVEN_PROXY=http://mihomo:7890，mihomo 规则 hdhaven.com 与
challenges.cloudflare.com 走 115 组）、补基线+微软字体后，Turnstile
仍一律 600010，真实登录页同样拿不到 token。没 key 时登录会报人话提示，
Cookie 方式不受影响；自动登录待换出口（fastxy/其它 VPS）再试。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx

HDHAVEN_BASE = "https://hdhaven.com"
# 可选出口代理（.env 的 HDHAVEN_PROXY，如 http://mihomo:7890）：CSX 时期
# 浏览器与登录请求同走 MP 代理；bero 直连出口被 Turnstile 判 600010 时，
# 浏览器求解与登录 POST 必须同走代理（token 与出口 IP 绑定），不能只走一边。
_PROXY = os.environ.get("HDHAVEN_PROXY", "").strip() or None
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)
# 站点按浏览器 Fetch Metadata 判定来源，缺 Sec-Fetch-* 的网页接口请求
# 会被 403 BROWSER_REQUIRED（CSX 现场结论），这里补齐浏览器 XHR 的头。
_HEADERS = {
    "User-Agent": _UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": f"{HDHAVEN_BASE}/",
    "Origin": HDHAVEN_BASE,
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Dest": "empty",
}

COOKIE_CACHE_TTL = 12 * 3600  # 登录 cookie 缓存 12 小时，失效由插件 force 刷新
FAILURE_CACHE_TTL = 30  # 同一账号密码登录失败 30 秒内不重复求解，防打爆站点
BROWSER_IDLE_SECONDS = 1800  # 常驻浏览器空闲回收阈值
TOKEN_TIMEOUT = 40  # Turnstile 求解超时（秒），与 CSX 一致


class HdhavenLoginError(RuntimeError):
    """hdhaven 登录失败，message 为可直接给用户看的人话。"""


# ==================== Turnstile 求解（移植 CSX cloudflare.py） ====================

_TURNSTILE_MOUNT_HTML = """<!doctype html><html><head><meta charset="utf-8">
<script src="https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit" defer></script>
</head><body><div id="verification" style="margin:80px"></div></body></html>"""

_TURNSTILE_RENDER_SCRIPT = """
({siteKey, action}) => {
    const stateName = 'hdhavenVerification';
    const previous = window[stateName];
    try {
        if (previous && previous.widget !== undefined) window.turnstile.remove(previous.widget);
    } catch (e) {}
    const state = {token: '', error: '', interactive: false};
    window[stateName] = state;
    state.widget = window.turnstile.render('#verification', {
        sitekey: siteKey, action: action || 'login', theme: 'light', language: 'zh-CN',
        appearance: 'interaction-only', execution: 'execute',
        'response-field': false,
        callback: token => { state.token = token; },
        'error-callback': code => { state.error = String(code || 'verification_failed'); },
        'expired-callback': () => { state.error = 'token_expired'; },
        'timeout-callback': () => { state.error = 'verification_timeout'; },
        'before-interactive-callback': () => { state.interactive = true; }
    });
    window.turnstile.execute(state.widget);
}
"""


def _click_challenge_frame(page) -> bool:
    """仅点击可见的 Cloudflare 验证框。"""
    for frame in page.frames:
        if urlsplit(frame.url).hostname != "challenges.cloudflare.com":
            continue
        try:
            element = frame.frame_element()
            if not element.is_visible():
                continue
            box = element.bounding_box()
            if box and box["width"] >= 60 and box["height"] >= 30:
                page.mouse.click(box["x"] + 30, box["y"] + box["height"] / 2)
                return True
        except Exception:
            continue
    return False


def _mount_turnstile_page(page) -> None:
    """把本地 Turnstile 挂载页注入 hdhaven.com/login，并等官方脚本就绪。"""
    url = f"{HDHAVEN_BASE}/login"
    page.route(
        url,
        lambda route: route.fulfill(
            status=200, content_type="text/html", body=_TURNSTILE_MOUNT_HTML
        ),
    )
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_function(
        "() => typeof window.turnstile?.render === 'function'", timeout=30000
    )


class _BrowserSession:
    """常驻 cloakbrowser 会话：浏览器只在会话线程内创建和使用
    （Playwright 同步 API 有线程亲和性），空闲超时自动回收。"""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="hdhaven-turnstile"
        )
        self._context = None
        self._page = None
        self._lock = threading.RLock()
        self._last_used = time.monotonic()
        self._idle_timer: Optional[threading.Timer] = None

    def run(self, callback, wait_timeout: float):
        self._cancel_idle_timer()
        try:
            future = self._executor.submit(self._run, callback)
            return future.result(timeout=wait_timeout)
        finally:
            self._last_used = time.monotonic()
            self._arm_idle_timer()

    def _run(self, callback):
        with self._lock:
            page = self._ensure_page()
            try:
                return callback(page)
            except Exception:
                self._close_locked()
                raise

    def _ensure_page(self):
        if self._page is not None and not self._page.is_closed():
            return self._page
        self._close_locked()
        try:
            from cloakbrowser import launch_context
        except ImportError as exc:
            raise HdhavenLoginError(
                "horizon 镜像未安装 cloakbrowser，无法自动登录 hdhaven"
            ) from exc
        try:
            self._context = launch_context(
                headless=True, proxy=_PROXY, humanize=True
            )
        except Exception as exc:
            if "license" in str(exc).lower():
                raise HdhavenLoginError(
                    "hdhaven 自动登录还差一步：cloakbrowser 需要免费 license key，"
                    "领取后填到 horizon 的 .env（CLOAKBROWSER_LICENSE_KEY）并重启 horizon"
                ) from exc
            raise
        self._page = self._context.new_page()
        try:
            self._page.set_default_timeout(30000)
        except Exception:
            pass
        _mount_turnstile_page(self._page)
        return self._page

    def click_challenge(self) -> bool:
        if self._page is None:
            return False
        return _click_challenge_frame(self._page)

    def _close_locked(self) -> None:
        context, self._context = self._context, None
        self._page = None
        if context is not None:
            try:
                context.close()
            except Exception:
                pass

    def _cancel_idle_timer(self) -> None:
        with self._lock:
            timer, self._idle_timer = self._idle_timer, None
        if timer is not None:
            timer.cancel()

    def _arm_idle_timer(self) -> None:
        timer = threading.Timer(float(BROWSER_IDLE_SECONDS), self._close_if_idle)
        timer.daemon = True
        with self._lock:
            previous, self._idle_timer = self._idle_timer, timer
        if previous is not None:
            previous.cancel()
        timer.start()

    def _close_if_idle(self) -> None:
        with self._lock:
            if self._context is None:
                return
            if time.monotonic() - self._last_used < BROWSER_IDLE_SECONDS:
                return
        try:
            self._executor.submit(self._close_locked).result(timeout=10)
            logging.info("hdhaven Turnstile 浏览器空闲回收")
        except Exception:
            pass


_SESSION = _BrowserSession()


def _mint_turnstile_token(site_key: str) -> str:
    """在常驻浏览器会话中渲染并执行 Turnstile，返回一次性 token。"""
    started = time.monotonic()

    def _flow(page) -> str:
        page.evaluate(
            _TURNSTILE_RENDER_SCRIPT, {"siteKey": site_key, "action": "login"}
        )
        clicked = False
        end = time.monotonic() + TOKEN_TIMEOUT
        while time.monotonic() < end:
            state = page.evaluate("() => window.hdhavenVerification || {}") or {}
            token = str(state.get("token") or "")
            if token:
                page.evaluate(
                    "() => { try { const s = window.hdhavenVerification;"
                    " if (s && s.widget !== undefined) window.turnstile.remove(s.widget); }"
                    " catch (e) {} window.hdhavenVerification = null; }"
                )
                return token
            error = str(state.get("error") or "")
            if error:
                raise HdhavenLoginError(f"hdhaven 人机验证失败：{error}")
            if state.get("interactive") and not clicked:
                clicked = _SESSION.click_challenge()
            page.wait_for_timeout(200)
        raise HdhavenLoginError(f"hdhaven 人机验证超过 {TOKEN_TIMEOUT} 秒未完成")

    token = _SESSION.run(_flow, wait_timeout=TOKEN_TIMEOUT + 60)
    logging.info("hdhaven Turnstile 求解完成，耗时 %.1fs", time.monotonic() - started)
    return token


def prewarm() -> None:
    """后台预热浏览器会话（挂载页就绪），让首次登录少等冷启动。"""

    def _warm() -> None:
        try:
            _SESSION.run(lambda page: None, wait_timeout=90)
            logging.info("hdhaven Turnstile 浏览器预热完成")
        except Exception as exc:
            logging.warning("hdhaven Turnstile 浏览器预热失败：%s", exc)

    threading.Thread(target=_warm, name="hdhaven-prewarm", daemon=True).start()


# ==================== 登录与 cookie 缓存 ====================

_site_key = ""
_cache: dict[str, dict[str, Any]] = {}
_cache_lock = threading.Lock()
_inflight: dict[str, asyncio.Task] = {}


def _cache_key(username: str, password: str) -> str:
    return hashlib.sha256(f"{username}\0{password}".encode()).hexdigest()


def _login_sync(username: str, password: str) -> str:
    """完整登录链路（同步，跑在线程里）：取 site key → 求 token → 登录换 cookie。"""
    global _site_key
    started = time.monotonic()
    with httpx.Client(headers=_HEADERS, timeout=15, proxy=_PROXY) as client:
        if not _site_key:
            conf = client.get(f"{HDHAVEN_BASE}/api/auth/registration-config")
            if conf.status_code == 200:
                _site_key = str(
                    ((conf.json().get("data") or {}).get("turnstile_site_key")) or ""
                ).strip()
        if not _site_key:
            raise HdhavenLoginError("hdhaven 无法获取人机验证 site key")
        token = _mint_turnstile_token(_site_key)
        resp = client.post(
            f"{HDHAVEN_BASE}/api/auth/login",
            json={
                "username": username,
                "password": password,
                "turnstile_token": token,
            },
        )
        try:
            data = resp.json()
        except ValueError as exc:
            raise HdhavenLoginError(
                f"hdhaven 登录返回非 JSON 内容（HTTP {resp.status_code}）"
            ) from exc
        if resp.status_code not in (200, 201) or not data.get("success"):
            msg = data.get("message") or "用户名或密码错误"
            # token 被拒（过期/风控）时清掉 site key 缓存，下次重新取
            if "验证" in str(msg) or "turnstile" in str(msg).lower():
                _site_key = ""
            raise HdhavenLoginError(f"hdhaven 登录失败：{msg}")
        cookies = dict(client.cookies)
        if not cookies.get("hdh_session"):
            raise HdhavenLoginError("hdhaven 登录成功但没有下发会话 Cookie")
        cookie = "; ".join(f"{name}={value}" for name, value in cookies.items())
    logging.info(
        "hdhaven 自动登录成功 user=%s 耗时 %.1fs", username, time.monotonic() - started
    )
    return cookie


async def get_cookie(
    username: str, password: str, force: bool = False, wait_seconds: float = 10
) -> dict[str, Any]:
    """取登录 cookie：命中缓存直接返回；未命中在后台登录，最多等 wait_seconds。

    返回 {"ok": True, "cookie": ...} / {"ok": False, "pending": True} /
    {"ok": False, "error": 人话}。后台登录不受等待超时影响，完成后进缓存，
    调用方稍后重试即可命中——这是为了适配 TTD 插件单站 15 秒时限。
    """
    username = str(username or "").strip()
    password = str(password or "")
    if not username or not password:
        return {"ok": False, "error": "hdhaven 登录缺少用户名或密码"}
    key = _cache_key(username, password)
    now = time.time()
    with _cache_lock:
        entry = _cache.get(key)
        if entry and not force:
            if entry.get("cookie") and now - entry["ts"] < COOKIE_CACHE_TTL:
                return {"ok": True, "cookie": entry["cookie"], "cached": True}
            if entry.get("error") and now - entry["ts"] < FAILURE_CACHE_TTL:
                return {"ok": False, "error": entry["error"]}
    task = _inflight.get(key)
    if task is None or task.done():
        async def _do_login() -> dict[str, Any]:
            try:
                cookie = await asyncio.to_thread(_login_sync, username, password)
                with _cache_lock:
                    _cache[key] = {"cookie": cookie, "ts": time.time()}
                return {"ok": True, "cookie": cookie}
            except HdhavenLoginError as exc:
                with _cache_lock:
                    _cache[key] = {"error": str(exc), "ts": time.time()}
                return {"ok": False, "error": str(exc)}
            except Exception as exc:  # 网络异常等，不缓存失败细节
                logging.warning("hdhaven 自动登录异常：%s", exc)
                return {"ok": False, "error": f"hdhaven 自动登录异常：{exc}"}
            finally:
                _inflight.pop(key, None)

        task = asyncio.create_task(_do_login())
        _inflight[key] = task
    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout=wait_seconds)
    except asyncio.TimeoutError:
        return {"ok": False, "pending": True}
