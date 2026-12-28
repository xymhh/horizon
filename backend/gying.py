"""观影 GYING 渠道：域名轮换 + PoW 浏览器验证 + Cookie 登录态。

实测（2026-12-28，bero）：
- gying.org/net 直连不通，gying.si 只剩跳转页，GET /urlop/ 返回当前
  中文域名列表（如 星际穿越.com），程序自动拉取逐个试。
- 真实域名先过自研 RSW 算力验证：GET /res/pow 拿 {N,x,t}，
  y = x^(2^t) mod N（t=200000，Python 大整数约 1.4 秒），
  POST /res/pow {y,id} 换 browser_verified cookie。
- 登录页有点击验证码，账号密码无法程序登录；走 Cookie 兜底，
  与 hdhaven 同规格。未登录页面标题「未登录，访问受限」。
"""

from __future__ import annotations

import re
import time

import httpx

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_HOST_LIST_URL = "https://www.gying.si/urlop/"
_FALLBACK_HOSTS = ["星际穿越.com", "教父.com", "黑客帝国.com"]
_host_cache: dict = {"hosts": [], "at": 0.0}


def _hosts() -> list[str]:
    if _host_cache["hosts"] and time.time() - _host_cache["at"] < 3600:
        return _host_cache["hosts"]
    hosts = []
    try:
        resp = httpx.get(_HOST_LIST_URL, headers={"User-Agent": _UA}, timeout=10)
        hosts = [str(h) for h in resp.json().get("host", []) if h]
    except Exception:
        hosts = []
    if not hosts:
        hosts = list(_FALLBACK_HOSTS)
    _host_cache.update(hosts=hosts, at=time.time())
    return hosts


def _base(host: str) -> str:
    return "https://www." + host.encode("idna").decode()


def _solve_pow(client: httpx.Client, base: str, page: str) -> bool:
    match = re.search(r'powChallengeId="([0-9a-f]+)"', page)
    cid = match.group(1) if match else ""
    resp = client.get(base + "/res/pow", headers={"X-Pow-Id": cid}, timeout=15)
    if resp.status_code != 200:
        return False
    data = resp.json()
    y = pow(int(data["x"], 16), 1 << int(data["t"]), int(data["N"], 16))
    resp = client.post(
        base + "/res/pow",
        data={"y": format(y, "x"), "id": data.get("challenge_id") or cid},
        timeout=15,
    )
    return resp.status_code == 200 and bool(resp.json().get("success"))


def fetch_page(cookie: str, path: str) -> tuple[str, str]:
    """带登录 Cookie 取页面，自动过 PoW；返回 (base, html)。"""
    last_error: Exception | None = None
    for host in _hosts()[:4]:
        base = _base(host)
        try:
            with httpx.Client(
                headers={"User-Agent": _UA, "Cookie": cookie},
                follow_redirects=True, timeout=20,
            ) as client:
                resp = client.get(base + path)
                if "powChallengeId" in resp.text:
                    if not _solve_pow(client, base, resp.text):
                        raise RuntimeError("观影浏览器验证没通过")
                    resp = client.get(base + path)
                if resp.status_code != 200:
                    raise RuntimeError(f"观影返回 HTTP {resp.status_code}")
                return base, resp.text
        except Exception as exc:  # 换下一个域名
            last_error = exc
    raise RuntimeError(f"观影站点连不上：{last_error}")


def profile(cookie: str) -> dict:
    if not cookie.strip():
        raise RuntimeError("未登录，点这里填 Cookie")
    _, page = fetch_page(cookie, "/user/account")
    if "未登录" in page[:2000]:
        raise RuntimeError("观影登录已失效，请重新填 Cookie")
    account = ""
    match = re.search(r'"(?:username|nickname|name)"\s*:\s*"([^"]{1,40})"', page)
    if match:
        account = match.group(1)
    return {"account": account or "观影账号", "points": None, "level": "", "vip": False}


def login(username: str, password: str) -> str:
    """账号密码登录换会话 Cookie。验证码只在风控触发时才要求
    （2026-12-28 bero 实测 dummy 账号直接返回账号不存在，无验证码）。"""
    last_error: Exception | None = None
    for host in _hosts()[:4]:
        base = _base(host)
        try:
            with httpx.Client(
                headers={"User-Agent": _UA}, follow_redirects=True, timeout=20,
            ) as client:
                resp = client.get(base + "/user/login")
                if "powChallengeId" in resp.text and not _solve_pow(client, base, resp.text):
                    raise RuntimeError("观影浏览器验证没通过")
                resp = client.post(
                    base + "/user/login",
                    data={"code": "", "siteid": 1, "dosubmit": 1,
                          "cookietime": 10506240,
                          "username": username, "password": password},
                    headers={"Referer": base + "/user/login"},
                )
                try:
                    payload = resp.json()
                except ValueError:
                    raise RuntimeError("观影登录返回异常，请稍后再试")
                if payload.get("code") != 200:
                    if payload.get("captcha"):
                        raise RuntimeError("观影要求点击验证码，暂时无法自动登录，请稍后再试或改填 Cookie")
                    raise RuntimeError(str(payload.get("msg") or "观影登录失败"))
                cookie = "; ".join(f"{k}={v}" for k, v in client.cookies.items())
                if not cookie:
                    raise RuntimeError("观影登录没拿到会话")
                return cookie
        except RuntimeError:
            raise
        except Exception as exc:
            last_error = exc
    raise RuntimeError(f"观影站点连不上：{last_error}")
