"""Re0（HDHive）账号密码登录：内嵌浏览器走真实登录页换 Cookie。

站点登录接口要求前端签名，普通 HTTP 请求会被拒；这里用视界已有的
cloakbrowser 打开 re0.me/login，填 Howard 自己的账号密码提交，
登录成功后取会话 Cookie 保存，后续搜索/解锁复用 Cookie。
浏览器单并发、用完立刻释放，不常驻、不预热（与 hdhaven 同规矩）。
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

RE0_BASE = "https://re0.me"
LOGIN_TIMEOUT = 45

_lock = threading.Lock()
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="re0-login")


class Re0LoginError(RuntimeError):
    """Re0 登录失败，message 为人话。"""


def _login_flow(username: str, password: str) -> tuple[str, dict]:
    try:
        from cloakbrowser import launch_context
    except ImportError as exc:
        raise Re0LoginError("视界镜像未安装浏览器组件，无法账号登录 Re0") from exc
    context = None
    try:
        try:
            context = launch_context(headless=True, humanize=True)
        except Exception as exc:
            if "license" in str(exc).lower():
                raise Re0LoginError(
                    "Re0 账号登录需要 cloakbrowser license key，"
                    "填到 horizon 的 .env（CLOAKBROWSER_LICENSE_KEY）并重启"
                ) from exc
            raise Re0LoginError(f"Re0 登录浏览器启动失败：{exc}") from exc
        page = context.new_page()
        page.set_default_timeout(30000)
        page.goto(f"{RE0_BASE}/login", wait_until="domcontentloaded", timeout=30000)
        # 用户名框：优先 autocomplete/name 特征，兜底第一个文本框
        user_box = None
        for selector in (
            "input[autocomplete='username']",
            "input[name='username']",
            "input[type='email']",
            "input[type='text']",
        ):
            loc = page.locator(selector).first
            try:
                if loc.count() and loc.is_visible():
                    user_box = loc
                    break
            except Exception:
                continue
        pass_box = page.locator("input[type='password']").first
        if user_box is None or not pass_box.count():
            raise Re0LoginError("Re0 登录页没找到账号密码输入框，站点可能改版")
        user_box.fill(username)
        pass_box.fill(password)
        clicked = False
        for selector in ("button[type='submit']", "button:has-text('登录')"):
            loc = page.locator(selector).first
            try:
                if loc.count() and loc.is_visible():
                    loc.click()
                    clicked = True
                    break
            except Exception:
                continue
        if not clicked:
            pass_box.press("Enter")
        deadline = time.monotonic() + LOGIN_TIMEOUT
        cookie = ""
        while time.monotonic() < deadline:
            cookies = context.cookies()
            jar = {c["name"]: c["value"] for c in cookies if c.get("value")}
            if jar.get("token") and jar.get("refresh_token"):
                cookie = "; ".join(f"{k}={v}" for k, v in jar.items())
                break
            if "/login" not in page.url and jar.get("token"):
                cookie = "; ".join(f"{k}={v}" for k, v in jar.items())
                break
            # 登录页出现明确错误就提前结束，不等满超时
            try:
                text = page.locator("body").inner_text(timeout=1000)
                for line in text.splitlines():
                    line = line.strip()
                    if any(w in line for w in ("密码错误", "账号不存在", "用户不存在", "登录失败", "验证失败")):
                        raise Re0LoginError(f"Re0 登录没成功：{line[:80]}")
            except Re0LoginError:
                raise
            except Exception:
                pass
            page.wait_for_timeout(500)
        if not cookie:
            hint = ""
            try:
                text = page.locator("body").inner_text(timeout=3000)
                for line in text.splitlines():
                    line = line.strip()
                    if any(w in line for w in ("错误", "失败", "验证", "不正确", "不存在")):
                        hint = line[:80]
                        break
            except Exception:
                pass
            raise Re0LoginError(
                f"Re0 登录没成功{('：' + hint) if hint else '，检查账号密码或改填 Cookie'}"
            )
        # 验证必须在浏览器内发：站点前端会给接口加签名，外部请求报签名缺失
        info = {}
        try:
            payload = page.evaluate(
                """async () => {
                    const r = await fetch('/api/customer/user/current', {credentials: 'include'});
                    return await r.json().catch(() => ({}));
                }"""
            )
            data = payload.get("data") if isinstance(payload, dict) else None
            me = data if isinstance(data, dict) else (payload if isinstance(payload, dict) else {})
            account = str(me.get("username") or me.get("name") or me.get("email") or "")
            info = {"account": account or username}
            points = me.get("points") or me.get("balance") or me.get("score")
            if points is not None:
                info["points"] = points
        except Exception:
            info = {"account": username}
        logging.info("Re0 账号登录成功 user=%s", username)
        return cookie, info
    finally:
        if context is not None:
            try:
                context.close()
            except Exception:
                pass


def login_and_verify(username: str, password: str) -> tuple[str, dict]:
    """同步登录（单并发排队），返回 (Cookie, 账号信息)，失败抛 Re0LoginError。"""
    username = str(username or "").strip()
    if not username or not password:
        raise Re0LoginError("请填写 Re0 用户名和密码")
    with _lock:
        future = _executor.submit(_login_flow, username, password)
        return future.result(timeout=LOGIN_TIMEOUT + 60)


def login_cookie(username: str, password: str) -> str:
    return login_and_verify(username, password)[0]
