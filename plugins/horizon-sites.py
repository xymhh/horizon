# 视界双站点：dian115（癫影 m.dian115.com）+ hdhaven（栖影 hdhaven.com）
#
# 两个站都走网页接口（凭据在「我的插件」设置里填，不写进代码）：
# - dian115：资源列表按 TMDB 编号读，不登录也能看；站点要求浏览器证明签名
#   （ECDSA P-256），这里用 cryptography 现场生成密钥签名。登录填邮箱+密码
#   即可（站点未开人机验证，2026-12-25 实测），插件自动登录换会话；
#   也可改填 Cookie。免费/已解锁的直接返回 115 分享链接。
# - hdhaven：资源列表必须登录。登录强制 Cloudflare 人机验证（Turnstile），
#   填账号+密码即可：插件调 horizon 内部接口，由 horizon 用常驻浏览器
#   求解人机验证并完成登录、缓存 Cookie（冷启动求解可能超过插件单站
#   15 秒时限，所以登录放 horizon 侧，插件只取 Cookie；首次可能报
#   「正在自动登录」，稍后重试命中缓存）。也可改填 Cookie，填了优先用。
# - 付费资源默认不解锁（max_unlock_points 默认 0）：列表里只给站点页链接
#   并标注积分。视界里点转存并确认积分后，会用 horizon-unlock: 标记标题
#   再调一次检索，插件核对积分不超过上限才真正解锁。
# 只返回 115 分享，离线/磁力/ED2K 不返回（视界只转 115）。

import base64
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request

PLUGIN_MANIFEST = {
    "schema_version": 1,
    "id": "horizon-sites",
    "name": "视界双站点 dian115+hdhaven",
    "version": "1.2.0",
    "description": "dian115（癫影）与 hdhaven（栖影）115 资源检索，两站都填账号密码自动登录，默认不花积分",
    "author": "Howard",
    "timeout": 60,
    "media_sources": [
        {"id": "dian115", "label": "dian115"},
        {"id": "hdhaven", "label": "hdhaven"},
    ],
    "inputs": [
        {
            "name": "dian115_email",
            "label": "dian115 邮箱",
            "type": "email",
            "required": False,
            "help": "m.dian115.com 登录邮箱，与密码一起填，插件自动登录。不填也能看资源列表。",
        },
        {
            "name": "dian115_password",
            "label": "dian115 密码",
            "type": "password",
            "required": False,
            "help": "m.dian115.com 登录密码。注意：插件设置在服务器本地明文保存。",
        },
        {
            "name": "dian115_cookie",
            "label": "dian115 Cookie（可选）",
            "type": "password",
            "required": False,
            "help": "填了邮箱密码就不用填这个；只填 Cookie 也能登录。",
        },
        {
            "name": "hdhaven_username",
            "label": "hdhaven 用户名",
            "type": "text",
            "required": False,
            "help": "hdhaven.com 登录用户名，与密码一起填，插件经 horizon 自动过人机验证登录。",
        },
        {
            "name": "hdhaven_password",
            "label": "hdhaven 密码",
            "type": "password",
            "required": False,
            "help": "hdhaven.com 登录密码。注意：插件设置在服务器本地明文保存。",
        },
        {
            "name": "hdhaven_cookie",
            "label": "hdhaven Cookie（可选）",
            "type": "password",
            "required": False,
            "help": "填了用户名密码就不用填这个；只填 Cookie 也能登录，且优先于账号密码。",
        },
        {
            "name": "max_unlock_points",
            "label": "单条付费解锁积分上限",
            "type": "number",
            "required": False,
            "default": 0,
            "min": 0,
            "help": "默认 0 = 不花积分。调高后，视界里确认过的单条解锁不超过这个积分才执行。",
        },
    ],
}

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DIAN_BASE = "https://m.dian115.com"
HDHAVEN_BASE = "https://hdhaven.com"
FREE_UNLOCK_CAP = 15  # 单次检索最多现场解锁多少条免费资源（15 秒时限内）


def _cookie(params, name):
    raw = str(params.get(name) or "").strip()
    if raw.lower().startswith("cookie:"):
        raw = raw[7:].strip()
    return raw


def _max_points(params):
    try:
        return max(0, int(params.get("max_unlock_points") or 0))
    except (TypeError, ValueError):
        return 0


def _http(method, url, cookie="", body=None, extra_headers=None, timeout=6):
    headers = {
        "User-Agent": UA,
        "Accept": "application/json",
        "X-Requested-With": "XMLHttpRequest",
        "sec-ch-ua": '"Chromium";v="131", "Google Chrome";v="131"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-origin",
    }
    if cookie:
        headers["Cookie"] = cookie
    if extra_headers:
        headers.update(extra_headers)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def _json(text):
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _b64u(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _remark(points, unlocked, ref, extra=""):
    cost = "免费" if not points else f"需{points}积分"
    state = "已解锁" if unlocked else "未解锁"
    parts = [cost, state]
    if extra:
        parts.append(extra)
    parts.append(f"horizon-ref={ref}")
    return " · ".join(parts)


# ==================== dian115（癫影） ====================


class DianClient:
    """带浏览器证明签名的 dian115 网页接口客户端。"""

    def __init__(self, cookie="", email="", password=""):
        self.cookie = cookie
        self.email = email
        self.password = password
        self._logged_in = False
        self.proof = None
        self.skew = 0
        self.key = None
        # 浏览器会话绑定站点下发的 Cookie，必须用同一个 jar 贯穿全程
        import http.cookiejar

        self._jar = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self._jar)
        )

    def _raw(self, method, path, body=None, headers=None):
        merged = {
            "User-Agent": UA,
            "Accept": "application/json",
            "Referer": DIAN_BASE + "/",
            "X-Requested-With": "XMLHttpRequest",
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "same-origin",
        }
        if self.cookie:
            merged["Cookie"] = self.cookie
        merged.update(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            merged["Content-Type"] = "application/json"
        request = urllib.request.Request(
            DIAN_BASE + path, data=data, headers=merged, method=method
        )
        try:
            with self._opener.open(request, timeout=6) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")

    def _ensure_session(self):
        if self.key is not None:
            return
        from cryptography.hazmat.primitives.asymmetric import ec

        self.key = ec.generate_private_key(ec.SECP256R1())
        status, text = self._raw("GET", "/api/portal/auth/browser-challenge")
        payload = _json(text) or {}
        if status != 200 or payload.get("code") != "ok":
            raise RuntimeError(f"dian115 浏览器证明获取失败（HTTP {status}）")
        self.proof = payload.get("proof")
        numbers = self.key.public_key().public_numbers()
        jwk = {
            "kty": "EC", "crv": "P-256",
            "x": _b64u(numbers.x.to_bytes(32, "big")),
            "y": _b64u(numbers.y.to_bytes(32, "big")),
        }
        headers = {}
        if self.proof:
            headers["X-Portal-Browser-Proof"] = self.proof
        status, text = self._raw(
            "POST", "/api/portal/auth/browser-session",
            body={"public_jwk": jwk}, headers=headers,
        )
        payload = _json(text) or {}
        if status != 200 or payload.get("code") != "ok":
            raise RuntimeError(f"dian115 浏览器会话登记失败（HTTP {status}）")
        server_ms = payload.get("server_time_ms")
        if server_ms:
            self.skew = int(server_ms) - int(time.time() * 1000)

    @property
    def has_auth(self):
        return bool(self.cookie or (self.email and self.password))

    def _login(self):
        # 邮箱+密码登录换会话 Cookie（站点未开人机验证）；失败抛出人话错误
        if self._logged_in or self.cookie or not (self.email and self.password):
            return
        self._logged_in = True
        try:
            self.call("POST", "/api/portal/auth/login", body={
                "email": self.email, "password": self.password,
                "turnstile_token": "",
            })
        except RuntimeError as exc:
            raise RuntimeError(
                f"dian115 邮箱密码登录失败，请检查插件设置：{exc}"
            ) from exc

    def call(self, method, path, body=None):
        self._ensure_session()
        if not path.endswith("/auth/login"):
            self._login()
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

        pathname = path.split("?", 1)[0]
        ts = str(int(time.time() * 1000) + self.skew)
        nonce = _b64u(secrets.token_bytes(24))
        message = (
            f"portal-browser-request/v1\n{method.upper()}\n{pathname}\n{ts}\n{nonce}"
        ).encode("utf-8")
        der = self.key.sign(message, ec.ECDSA(hashes.SHA256()))
        r_value, s_value = decode_dss_signature(der)
        signature = _b64u(r_value.to_bytes(32, "big") + s_value.to_bytes(32, "big"))
        headers = {
            "X-Portal-Browser-TS": ts,
            "X-Portal-Browser-Nonce": nonce,
            "X-Portal-Browser-Sig": signature,
        }
        if self.proof:
            headers["X-Portal-Browser-Proof"] = self.proof
        status, text = self._raw(method, path, body=body, headers=headers)
        payload = _json(text)
        if payload is None:
            raise RuntimeError(f"dian115 返回非 JSON 内容（HTTP {status}）")
        if status < 200 or status >= 300 or payload.get("code") not in (None, "ok"):
            msg = payload.get("msg") or payload.get("message") or payload.get("code") or ""
            raise RuntimeError(f"dian115 接口失败（HTTP {status}）：{msg}"[:200])
        return payload


def _dian_resource_key(media_type, tmdb_id):
    raw = bytearray(f"1|tmdb|{media_type}|{tmdb_id}|0".encode("utf-8"))
    mask = (55, 161, 92, 233)
    for index in range(len(raw)):
        raw[index] ^= mask[index % 4]
    return _b64u(bytes(raw))


def _dian_shares(client, media_type, tmdb_id):
    payload = client.call(
        "GET", "/api/portal/resource-detail?key=" + _dian_resource_key(media_type, tmdb_id)
    )
    shares = []
    for share in payload.get("shares") or []:
        if not isinstance(share, dict):
            continue
        if share.get("share_kind") != "115":
            continue
        if share.get("status") not in (None, "", "active"):
            continue
        if not share.get("id"):
            continue
        shares.append(share)
    return shares


def _dian_cost(share):
    cost = share.get("unlock_cost")
    if cost is None:
        cost = share.get("unlock_cost_override")
    try:
        return max(0, int(cost)) if cost is not None else 0
    except (TypeError, ValueError):
        return 0


def _dian_owned_link(share):
    for field in ("url_115", "url"):
        value = str(share.get(field) or "").strip()
        if "115.com/s/" in value or "115cdn.com/s/" in value:
            return value, str(share.get("receive_code") or "").strip()
    code = str(share.get("share_code") or "").strip()
    if code:
        if "115.com/s/" in code or "115cdn.com/s/" in code:
            return code, str(share.get("receive_code") or "").strip()
        return f"https://115cdn.com/s/{code}", str(share.get("receive_code") or "").strip()
    return "", ""


def _dian_title(share):
    name = ""
    for field in ("title_override", "file_name", "offline_title", "resource_title"):
        name = str(share.get(field) or "").strip()
        if name:
            break
    name = name or "未命名资源"
    seasons = [s.strip() for s in str(share.get("seasons_csv") or "").split(",") if s.strip()]
    episodes = [e.strip() for e in str(share.get("episodes") or "").split(",") if e.strip().isdigit()]
    mark = ""
    if len(seasons) > 1:
        mark = f"S{int(seasons[0]):02d}-S{int(seasons[-1]):02d}"
    elif seasons and episodes:
        lo, hi = int(episodes[0]), int(episodes[-1])
        mark = f"S{int(seasons[0]):02d}E{lo:02d}" + (f"-E{hi:02d}" if hi > lo else "")
    elif seasons:
        mark = f"S{int(seasons[0]):02d}"
    if mark and mark not in name.upper():
        name = f"[{mark}] {name}"
    return name[:500]


def _dian_item(share, url, password, unlocked):
    cost = _dian_cost(share)
    ref = f"{share.get('id')}:{share.get('resource_id') or 0}"
    tag = share.get("tag_decoded") if isinstance(share.get("tag_decoded"), dict) else {}
    sharer = share.get("sharer")
    if isinstance(sharer, dict):
        sharer = sharer.get("nickname") or sharer.get("name") or sharer.get("username") or ""
    episode_count = share.get("episode_count") or 0
    extra = f"共{episode_count}集" if episode_count else ""
    item = {
        "title": _dian_title(share),
        "url": url,
        "remark": _remark(cost, unlocked, ref, extra),
        "size": str(share.get("total_size_human") or ""),
        "sharer": str(sharer or ""),
        "published_at": str(share.get("created_at") or ""),
    }
    if password:
        item["password"] = password
    if tag.get("resolution"):
        item["resolution"] = [str(tag["resolution"])]
    if tag.get("source"):
        item["source_tags"] = [str(tag["source"])]
    subtitle = str(share.get("subtitle_label") or "").strip()
    if subtitle:
        item["subtitle_languages"] = [subtitle]
    elif share.get("has_chinese_subtitle"):
        item["subtitle_languages"] = ["中文"]
    if url.startswith(DIAN_BASE):
        item["link_type"] = "page"
    return {k: v for k, v in item.items() if v not in ("", [], None)}


def _dian_unlock(client, share):
    body = {"share_id": int(share["id"])}
    if share.get("resource_id"):
        body["resource_id"] = int(share["resource_id"])
    payload = client.call("POST", "/api/portal/unlock", body=body)
    result = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
    url, password = _dian_owned_link(result)
    if not url:
        raise RuntimeError("dian115 解锁成功但没有返回 115 链接")
    return url, password


def _dian_client(params):
    return DianClient(
        cookie=_cookie(params, "dian115_cookie"),
        email=str(params.get("dian115_email") or "").strip(),
        password=str(params.get("dian115_password") or ""),
    )


def _search_dian115(query, params):
    client = _dian_client(params)
    media_type = query.get("media_type") or "tv"
    tmdb_id = query.get("tmdb_id")
    if not tmdb_id:
        return {"items": []}
    shares = _dian_shares(client, media_type, int(tmdb_id))
    shares.sort(key=lambda s: (
        0 if (_dian_owned_link(s)[0] or _dian_cost(s) == 0) else 1,
        -(s.get("episode_count") or 0),
        -(s.get("total_size_bytes") or 0),
    ))
    items = []
    free_unlocked = 0
    deadline = time.time() + 12
    for share in shares[:100]:
        cost = _dian_cost(share)
        url, password = _dian_owned_link(share)
        unlocked = bool(url) or bool(share.get("is_unlocked"))
        if not url and cost == 0 and client.has_auth and free_unlocked < FREE_UNLOCK_CAP \
                and time.time() < deadline:
            try:
                url, password = _dian_unlock(client, share)
                unlocked = True
                free_unlocked += 1
            except Exception:
                url, password = "", ""
        if not url:
            url = DIAN_BASE + "/"
        items.append(_dian_item(share, url, password, unlocked))
    return {"items": items}


def _unlock_dian115(ref, declared_points, query, params):
    client = _dian_client(params)
    if not client.has_auth:
        raise RuntimeError("未填 dian115 邮箱密码，无法解锁，请在 TTD 我的插件里填写")
    share_id = ref.split(":", 1)[0]
    shares = _dian_shares(client, query.get("media_type") or "tv", int(query.get("tmdb_id") or 0))
    share = next((s for s in shares if str(s.get("id")) == share_id), None)
    if share is None:
        raise RuntimeError("dian115 资源已不存在或已下架")
    cost = _dian_cost(share)
    url, password = _dian_owned_link(share)
    if not url:
        cap = _max_points(params)
        if cost > 0 and cost > cap:
            raise RuntimeError(
                f"该资源需 {cost} 积分，超过插件单条解锁上限 {cap}，"
                "请在 TTD 我的插件里调高上限后再转存"
            )
        if cost > declared_points:
            raise RuntimeError(f"该资源实际需 {cost} 积分，与确认的 {declared_points} 不符，已停止解锁")
        url, password = _dian_unlock(client, share)
    return {"items": [_dian_item(share, url, password, True)]}


# ==================== hdhaven（栖影） ====================

# horizon 内部自动登录接口（同一 Docker 网络内直连，只供插件调用）
HORIZON_BASE = os.environ.get("HORIZON_BASE_URL", "http://horizon:8000").rstrip("/")
_hdhaven_cookie_cache = {}


def _hdhaven_cookie(params, force=False):
    # 手填 Cookie 优先；否则用账号密码经 horizon 自动登录换 Cookie（horizon 侧缓存）
    cookie = _cookie(params, "hdhaven_cookie")
    if cookie:
        return cookie
    username = str(params.get("hdhaven_username") or "").strip()
    password = str(params.get("hdhaven_password") or "")
    if not username or not password:
        raise RuntimeError("未填 hdhaven 用户名密码，请在 TTD 我的插件里填写")
    if not force and username in _hdhaven_cookie_cache:
        return _hdhaven_cookie_cache[username]
    try:
        status, text = _http(
            "POST", HORIZON_BASE + "/api/internal/hdhaven/login",
            body={"username": username, "password": password, "force": force},
            timeout=11,
        )
    except Exception as exc:
        raise RuntimeError(f"连不上 horizon 自动登录服务：{exc}") from exc
    payload = _json(text) or {}
    if payload.get("pending"):
        raise RuntimeError("hdhaven 正在自动登录（过人机验证中），请稍后再试")
    if not payload.get("ok") or not payload.get("cookie"):
        raise RuntimeError(payload.get("error") or f"hdhaven 自动登录失败（HTTP {status}）")
    _hdhaven_cookie_cache[username] = payload["cookie"]
    return payload["cookie"]


def _hdhaven_call(params, method, path, body=None):
    cookie = _hdhaven_cookie(params)
    status, text = _http(
        method, HDHAVEN_BASE + path, cookie=cookie, body=body,
        extra_headers={"Referer": HDHAVEN_BASE + "/"},
    )
    if status == 401 and not _cookie(params, "hdhaven_cookie"):
        # 自动登录的 Cookie 失效：让 horizon 强制重新登录一次再重试
        cookie = _hdhaven_cookie(params, force=True)
        status, text = _http(
            method, HDHAVEN_BASE + path, cookie=cookie, body=body,
            extra_headers={"Referer": HDHAVEN_BASE + "/"},
        )
    payload = _json(text)
    if payload is None:
        raise RuntimeError(f"hdhaven 返回非 JSON 内容（HTTP {status}）")
    if status == 401:
        raise RuntimeError("hdhaven 登录已失效，请检查插件设置里的用户名密码（或更新 Cookie）")
    if status < 200 or status >= 300 or payload.get("success") is False:
        msg = payload.get("message") or payload.get("error") or payload.get("code") or ""
        raise RuntimeError(f"hdhaven 接口失败（HTTP {status}）：{msg}"[:200])
    return payload


def _hdhaven_shares(params, media_type, tmdb_id):
    payload = _hdhaven_call(params, "GET", f"/api/resources/{media_type}/{tmdb_id}")
    shares = []
    for share in payload.get("data") or []:
        if not isinstance(share, dict) or not share.get("slug"):
            continue
        if str(share.get("pan_type") or "").strip() not in ("115", "115网盘"):
            continue
        if str(share.get("validate_status") or "").lower() == "invalid":
            continue
        shares.append(share)
    return shares


def _hdhaven_cost(share):
    cost = share.get("unlock_points")
    try:
        return max(0, int(cost)) if cost is not None else 0
    except (TypeError, ValueError):
        return 0


def _hdhaven_owned_link(share):
    url = str(share.get("url") or "").strip()
    if "115.com/s/" in url or "115cdn.com/s/" in url:
        return url, str(share.get("access_code") or "").strip()
    return "", ""


def _hdhaven_item(share, url, password, unlocked):
    cost = _hdhaven_cost(share)
    title = str(share.get("title") or share.get("media_title") or "未命名资源").strip()
    episode_range = str(share.get("episode_range") or "").strip()
    item = {
        "title": title[:500],
        "url": url,
        "remark": _remark(cost, unlocked, str(share.get("slug")), episode_range),
        "size": str(share.get("share_size") or ""),
        "published_at": str(share.get("created_at") or ""),
    }
    if password:
        item["password"] = password
    for field, key in (
        ("video_resolution", "resolution"),
        ("source", "source_tags"),
        ("subtitle_language", "subtitle_languages"),
        ("subtitle_type", "subtitle_types"),
    ):
        values = share.get(field)
        if isinstance(values, list) and values:
            item[key] = [str(v) for v in values if str(v).strip()]
        elif isinstance(values, str) and values.strip():
            item[key] = [values.strip()]
    if url.startswith(HDHAVEN_BASE):
        item["link_type"] = "page"
    return {k: v for k, v in item.items() if v not in ("", [], None)}


def _hdhaven_unlock(params, share):
    payload = _hdhaven_call(
        params, "POST", "/api/resources/unlock", body={"slug": share["slug"]}
    )
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    url = str(data.get("url") or "").strip()
    if "115.com/s/" not in url and "115cdn.com/s/" not in url:
        raise RuntimeError("hdhaven 解锁成功但没有返回 115 链接")
    return url, str(data.get("access_code") or "").strip()


def _search_hdhaven(query, params):
    media_type = query.get("media_type") or "tv"
    tmdb_id = query.get("tmdb_id")
    if not tmdb_id:
        return {"items": []}
    shares = _hdhaven_shares(params, media_type, int(tmdb_id))
    shares.sort(key=lambda s: (
        0 if (_hdhaven_owned_link(s)[0] or _hdhaven_cost(s) == 0) else 1,
        -(s.get("file_count") or 0),
    ))
    items = []
    free_unlocked = 0
    deadline = time.time() + 12
    for share in shares[:100]:
        cost = _hdhaven_cost(share)
        url, password = _hdhaven_owned_link(share)
        unlocked = bool(url) or bool(share.get("is_unlocked"))
        if not url and cost == 0 and free_unlocked < FREE_UNLOCK_CAP \
                and time.time() < deadline:
            try:
                url, password = _hdhaven_unlock(params, share)
                unlocked = True
                free_unlocked += 1
            except Exception:
                url, password = "", ""
        if not url:
            url = HDHAVEN_BASE + "/"
        items.append(_hdhaven_item(share, url, password, unlocked))
    return {"items": items}


def _unlock_hdhaven(ref, declared_points, query, params):
    shares = _hdhaven_shares(params, query.get("media_type") or "tv", int(query.get("tmdb_id") or 0))
    share = next((s for s in shares if str(s.get("slug")) == ref), None)
    if share is None:
        raise RuntimeError("hdhaven 资源已不存在或已下架")
    cost = _hdhaven_cost(share)
    url, password = _hdhaven_owned_link(share)
    if not url:
        cap = _max_points(params)
        if cost > 0 and cost > cap:
            raise RuntimeError(
                f"该资源需 {cost} 积分，超过插件单条解锁上限 {cap}，"
                "请在 TTD 我的插件里调高上限后再转存"
            )
        if cost > declared_points:
            raise RuntimeError(f"该资源实际需 {cost} 积分，与确认的 {declared_points} 不符，已停止解锁")
        url, password = _hdhaven_unlock(params, share)
    return {"items": [_hdhaven_item(share, url, password, True)]}


# ==================== 插件入口 ====================

_UNLOCK_RE = re.compile(r"^horizon-unlock:(.+):(\d+)$")


def search_resources(query, params, context):
    source_id = query.get("source_id")
    title = str(query.get("title") or "")
    match = _UNLOCK_RE.match(title.strip())
    if match:
        ref, declared = match.group(1), int(match.group(2))
        if source_id == "dian115":
            return _unlock_dian115(ref, declared, query, params)
        if source_id == "hdhaven":
            return _unlock_hdhaven(ref, declared, query, params)
        raise RuntimeError(f"未知站点 {source_id}")
    if source_id == "dian115":
        return _search_dian115(query, params)
    if source_id == "hdhaven":
        return _search_hdhaven(query, params)
    raise RuntimeError(f"未知站点 {source_id}")


def run(params, context):
    lines = ["视界双站点：dian115 + hdhaven，默认不花积分。"]
    dian_client = _dian_client(params)
    if dian_client.has_auth:
        try:
            payload = dian_client.call("GET", "/api/portal/me")
            user = payload.get("user") or {}
            lines.append(
                f"dian115 登录有效：{user.get('nickname') or ''}，积分 {user.get('points')}"
            )
        except Exception as exc:
            lines.append(f"dian115 登录检查失败：{exc}")
    else:
        lines.append("dian115 未填邮箱密码：能看列表，免费/已解锁转存需填。")
    if _cookie(params, "hdhaven_cookie") or (
        str(params.get("hdhaven_username") or "").strip()
        and str(params.get("hdhaven_password") or "")
    ):
        try:
            payload = _hdhaven_call(params, "GET", "/api/auth/me")
            data = payload.get("data") or {}
            user = data.get("user") if isinstance(data.get("user"), dict) else data
            name = user.get("nickname") or user.get("username") or ""
            lines.append(f"hdhaven 登录有效：{name}，积分 {user.get('points')}")
        except Exception as exc:
            lines.append(f"hdhaven 登录检查失败：{exc}")
    else:
        lines.append("hdhaven 未填用户名密码：无法检索。")
    lines.append(f"单条付费解锁上限：{_max_points(params)} 积分（0 = 不花积分）。")
    return "\n".join(lines)
