"""视界自有三渠道客户端（dian115/hdhaven），不经 TTD。

凭据来自视界 config 目录的 channel_credentials.json；hdhaven 账号密码
由 main 用内嵌浏览器换 Cookie 后注入 params["hdhaven_cookie"]。
"""
import base64
import json
import os
import pathlib
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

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


def _dian_page_url(share_id) -> str:
    """dian115 分享解锁页 /s/{key}，key 是站点前端的 XOR+base64url 编码。"""
    import base64
    raw = f"1|share|other|{int(share_id)}|0".encode()
    xored = bytes(b ^ [55, 161, 92, 233][i % 4] for i, b in enumerate(raw))
    return DIAN_BASE + "/s/" + base64.urlsafe_b64encode(xored).decode().rstrip("=")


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
        "page_url": _dian_page_url(share.get("id") or 0),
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
        raise RuntimeError("未填 dian115 邮箱密码，无法解锁，请在视界设置里填写")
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
                f"该资源需 {cost} 积分，超过视界单条解锁上限 {cap}，"
                "请在视界设置里调高上限后再转存"
            )
        if cost > declared_points:
            raise RuntimeError(f"该资源实际需 {cost} 积分，与确认的 {declared_points} 不符，已停止解锁")
        url, password = _dian_unlock(client, share)
    return {"items": [_dian_item(share, url, password, True)]}


# ==================== hdhaven（栖影） ====================

class HdhavenAuthError(RuntimeError):
    """Hdhaven session expired and can be refreshed by the authenticated API layer."""


def _hdhaven_cookie(params):
    cookie = _cookie(params, "hdhaven_cookie")
    if cookie:
        return cookie
    raise RuntimeError("hdhaven 未拿到登录态，请在视界设置里点 hdhaven 登录或改填 Cookie")


def _hdhaven_call(params, method, path, body=None):
    cookie = _hdhaven_cookie(params)
    status, text = _http(
        method, HDHAVEN_BASE + path, cookie=cookie, body=body,
        extra_headers={"Referer": HDHAVEN_BASE + "/"},
    )
    if status == 401:
        raise HdhavenAuthError("hdhaven 登录已失效，需要刷新会话")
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
        if str(share.get("pan_type") or "").strip() not in ("115", "115网盘", "quark", "夸克", "夸克网盘"):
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
    if "115.com/s/" in url or "115cdn.com/s/" in url or "pan.quark.cn/s/" in url:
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
                f"该资源需 {cost} 积分，超过视界单条解锁上限 {cap}，"
                "请在视界设置里调高上限后再转存"
            )
        if cost > declared_points:
            raise RuntimeError(f"该资源实际需 {cost} 积分，与确认的 {declared_points} 不符，已停止解锁")
        url, password = _hdhaven_unlock(params, share)
    return {"items": [_hdhaven_item(share, url, password, True)]}



# ==================== 凭据存储（视界 config 目录，0600） ====================

CREDENTIAL_KEYS = [
    "dian115_email", "dian115_password", "dian115_cookie",
    "hdhaven_username", "hdhaven_password", "hdhaven_cookie",
    "hdhaven_turnstile_solver_url", "hdhaven_turnstile_solver_key",
    "re0_username", "re0_password", "re0_cookie",
    "re0_client_secret", "re0_access_token", "re0_refresh_token",
    "re0_enabled", "dian115_enabled", "hdhaven_enabled",
    "gying_username", "gying_password", "gying_cookie", "gying_enabled",
    "max_unlock_points",
]


def load_credentials(path) -> dict:
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: data.get(k, "") for k in CREDENTIAL_KEYS} if isinstance(data, dict) else {}


def save_credentials(path, updates: dict) -> dict:
    current = load_credentials(path)
    for key in CREDENTIAL_KEYS:
        if key in updates:
            value = updates[key]
            # 空串/掩码表示未改，保留旧值；显式 null 表示清除
            if value is None:
                current[key] = ""
            elif key.endswith("_enabled"):
                current[key] = bool(value)
            elif str(value).strip() and str(value).strip() != "********":
                current[key] = value if key == "max_unlock_points" else str(value).strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(current, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return current


def masked_credentials(path) -> dict:
    creds = load_credentials(path)
    out = {}
    for key in CREDENTIAL_KEYS:
        value = creds.get(key, "")
        if key.endswith("_enabled"):
            out[key] = channel_enabled(creds, key[:-len("_enabled")])
            out[key + "_configured"] = True
        elif key == "max_unlock_points":
            out[key] = int(value or 0)
            out[key + "_configured"] = True
        elif key.endswith(("_email", "_username", "_solver_url")):
            out[key] = str(value or "")
            out[key + "_configured"] = bool(str(value or "").strip())
        else:
            out[key] = ""
            out[key + "_configured"] = bool(str(value or "").strip())
    return out


def search_site(site: str, media_type: str, tmdb_id: int, params: dict, title: str = "", year: str = "") -> list[dict]:
    query = {"media_type": media_type, "tmdb_id": tmdb_id}
    if site == "dian115":
        return _search_dian115(query, params)["items"]
    if site == "hdhaven":
        return _search_hdhaven(query, params)["items"]
    if site == "gying":
        from . import gying
        return gying.search_resources(_cookie(params, "gying_cookie"), title, year, media_type)
    raise RuntimeError(f"未知站点 {site}")


def unlock_site(site: str, ref: str, declared_points: int, media_type: str, tmdb_id: int, params: dict) -> dict:
    query = {"media_type": media_type, "tmdb_id": tmdb_id}
    if site == "dian115":
        return _unlock_dian115(ref, declared_points, query, params)["items"][0]
    if site == "hdhaven":
        return _unlock_hdhaven(ref, declared_points, query, params)["items"][0]
    if site == "gying":
        raise RuntimeError("观影渠道接入中")
    raise RuntimeError(f"未知站点 {site}")


# ==================== Re0（HDHive）直连 ====================

# 由适配器注入（独立版读 RE0_BASE_URL 环境变量）；核心库不直读环境变量。
RE0_BASE = "https://re0.me"


def _re0_headers(params: dict) -> dict:
    headers = {"User-Agent": UA, "Accept": "application/json"}
    secret = str(params.get("re0_client_secret") or "").strip()
    token = str(params.get("re0_access_token") or "").strip()
    if secret:
        headers["X-API-Key"] = secret
    if token:
        headers["Authorization"] = f"Bearer {token}"
    cookie = _cookie(params, "re0_cookie")
    if cookie:
        headers["Cookie"] = cookie
    return headers


def re0_configured(params: dict) -> bool:
    return bool(
        (str(params.get("re0_client_secret") or "").strip() and str(params.get("re0_access_token") or "").strip())
        or _cookie(params, "re0_cookie")
    )


def _re0_call(params: dict, method: str, path: str, body=None, timeout: float = 30) -> dict:
    if not re0_configured(params):
        raise RuntimeError("Re0 未配置：请在视界设置里填 OpenAPI Secret+Token 或网页 Cookie")
    headers = _re0_headers(params)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(RE0_BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        payload = _json(exc.read().decode("utf-8", "replace")) or {}
        msg = payload.get("message") or payload.get("description") or payload.get("code") or f"HTTP {exc.code}"
        raise RuntimeError(f"Re0 接口失败：{msg}"[:200]) from exc
    if isinstance(payload, dict) and payload.get("success") is False:
        raise RuntimeError(f"Re0 接口失败：{payload.get('message') or payload.get('code') or '未知错误'}"[:200])
    return payload if isinstance(payload, dict) else {"data": payload}


def re0_me(params: dict) -> dict:
    if not (str(params.get("re0_client_secret") or "").strip()
            and str(params.get("re0_access_token") or "").strip()):
        # 网页 Cookie 没有 API Key，调 /api/open/me 必报 API Key is required；
        # 用详情页探活：没被踢回登录页即登录态有效
        cookie = _cookie(params, "re0_cookie")
        if not cookie:
            raise RuntimeError("Re0 未配置：请在视界设置里填账号密码登录")
        page = _re0_fetch_page(cookie, "/tmdb/tv/106449")
        if "<title>登录" in page:
            raise RuntimeError("Re0 登录已失效，请在视界设置里重新登录")
        return {"username": str(params.get("re0_username") or "")}
    payload = _re0_call(params, "GET", "/api/open/me")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    return data


def _re0_open_configured(params: dict) -> bool:
    return bool(str(params.get("re0_client_secret") or "").strip()
                and str(params.get("re0_access_token") or "").strip())


_RE0_REDIRECT_RE = re.compile(
    r"NEXT_REDIRECT;(?:replace|push);"
    r"((?:\\/|/)(?:resource(?:\\/|/)[A-Za-z0-9_-]+(?:\\/|/)[A-Za-z0-9_-]+|"
    r"resource(?:\\/|/)[A-Za-z0-9_-]+|movie(?:\\/|/)[A-Za-z0-9_-]+|"
    r"tv(?:\\/|/)[A-Za-z0-9_-]+));[0-9]{3};", re.I)
_RE0_SCRIPT_RE = re.compile(r"self\.__next_f\.push\((\[.*?\])\)</script>", re.S)


def _re0_fetch_page(cookie: str, path: str) -> str:
    request = urllib.request.Request(
        RE0_BASE + path,
        headers={"Cookie": cookie, "User-Agent": UA, "Accept": "text/html",
                 "Referer": RE0_BASE + "/"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Re0 网页搜索失败（HTTP {exc.code}），登录可能已失效，请重新登录") from exc


def _re0_group_data(page_text: str) -> dict | None:
    decoder = json.JSONDecoder()
    for script_match in _RE0_SCRIPT_RE.finditer(page_text or ""):
        try:
            payload = json.loads(script_match.group(1))
        except (TypeError, ValueError):
            continue
        for fragment in (payload if isinstance(payload, list) else [payload]):
            if not isinstance(fragment, str) or "groupData" not in fragment:
                continue
            for start, char in enumerate(fragment):
                if char not in "[{":
                    continue
                try:
                    parsed, _ = decoder.raw_decode(fragment, start)
                except ValueError:
                    continue
                stack = [parsed]
                while stack:
                    current = stack.pop()
                    if isinstance(current, dict):
                        if isinstance(current.get("groupData"), dict):
                            return current["groupData"]
                        stack.extend(current.values())
                    elif isinstance(current, list):
                        stack.extend(current)
    return None


def _tag_list(value) -> list:
    if isinstance(value, list):
        return [str(v) for v in value if str(v or "").strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _re0_web_row(row: dict, pan_type: str = "115") -> dict:
    user = row.get("user") if isinstance(row.get("user"), dict) else {}
    return {
        **row,
        "pan_type": pan_type,
        "size": row.get("share_size") or "",
        "published_at": row.get("submitted_at") or row.get("created_at") or "",
        "sharer": str(user.get("username") or user.get("name") or user.get("nickname") or ""),
        "resolution_tags": _tag_list(row.get("video_resolution")),
        "subtitle_languages": _tag_list(row.get("subtitle_language")),
        "subtitle_types": _tag_list(row.get("subtitle_type")),
        "source_tags": _tag_list(row.get("source")),
    }


def _re0_web_search(params: dict, media_type: str, tmdb_id: int) -> list[dict]:
    """账号登录只有网页 Cookie 时走详情页内嵌 groupData（只取 115/夸克组）。

    /api/open/* 需要 API Key，网页 Cookie 调它必然报 API Key is required。
    """
    cookie = _cookie(params, "re0_cookie")
    entry = _re0_fetch_page(cookie, f"/tmdb/{media_type}/{tmdb_id}")
    if "<title>登录" in entry:
        raise RuntimeError("Re0 登录已失效，请在视界设置里重新登录")
    group = _re0_group_data(entry)
    if group is None:
        match = _RE0_REDIRECT_RE.search(entry)
        if not match:
            return []
        detail = _re0_fetch_page(cookie, match.group(1).replace("\\/", "/"))
        if "<title>登录" in detail:
            raise RuntimeError("Re0 登录已失效，请在视界设置里重新登录")
        group = _re0_group_data(detail)
    rows = []
    for key, pan_type in (("115", "115"), ("quark", "quark")):
        rows.extend(_re0_web_row(row, pan_type) for row in (group or {}).get(key) or [] if isinstance(row, dict))
    return rows


def re0_search(params: dict, media_type: str, tmdb_id: int) -> list[dict]:
    if not _re0_open_configured(params):
        if _cookie(params, "re0_cookie"):
            return _re0_web_search(params, media_type, tmdb_id)
        raise RuntimeError("Re0 未配置：请在视界设置里填账号密码登录")
    payload = _re0_call(params, "GET", f"/api/open/resources/{media_type}/{tmdb_id}", timeout=60)
    data = payload.get("data")
    rows = data if isinstance(data, list) else (data.get("items") if isinstance(data, dict) else [])
    return [row for row in rows or [] if isinstance(row, dict)]


def re0_unlock(params: dict, slug: str) -> dict:
    if not _re0_open_configured(params):
        cookie = _cookie(params, "re0_cookie")
        if not cookie:
            raise RuntimeError("Re0 未配置：请在视界设置里填账号密码登录")
        # 网页 Cookie 解锁走内嵌浏览器点资源页解锁按钮（确认/上限已在上层把关）
        try:
            from . import re0_login
        except ImportError:
            import re0_login  # type: ignore
        return re0_login.unlock_resource(cookie, slug)
    payload = _re0_call(params, "POST", "/api/open/resources/unlock", body={"slug": slug}, timeout=60)
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    url = str(data.get("full_url") or data.get("url") or "").strip()
    return {"share_url": url, "password": str(data.get("access_code") or ""), "already_owned": bool(data.get("already_owned"))}


# ==================== 115 分享直转（视界自己的 115 Cookie） ====================

def parse_115_share(url: str, password: str = "") -> tuple[str, str]:
    parsed = urllib.parse.urlparse(str(url or ""))
    match = re.search(r"/s/([A-Za-z0-9]+)", parsed.path)
    code = match.group(1) if match else ""
    query = urllib.parse.parse_qs(parsed.query)
    receive = password or (query.get("password") or query.get("pwd") or [""])[0]
    return code, str(receive or "")


def _115_share_top_ids(cookie: str, code: str, receive: str, timeout: float) -> list[str]:
    """115 share/receive 不接受 file_id=0，必须传分享顶层真实文件/目录 ID。"""
    ids: list[str] = []
    offset = 0
    while True:
        query = urllib.parse.urlencode({
            "share_code": code, "receive_code": receive,
            "cid": "0", "limit": "1000", "offset": str(offset),
        })
        request = urllib.request.Request(
            "https://webapi.115.com/share/snap?" + query,
            headers={"Cookie": cookie, "User-Agent": UA, "Referer": "https://115.com/"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"115 分享读取失败（HTTP {exc.code}）") from exc
        if not payload.get("state"):
            error = str(payload.get("error") or payload.get("errno") or "未知错误")
            raise RuntimeError(f"115 分享读取失败：{error}"[:200])
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        rows = data.get("list") if isinstance(data.get("list"), list) else []
        for row in rows:
            if not isinstance(row, dict):
                continue
            item_id = str(row.get("fid") or row.get("cid") or "").strip()
            if item_id and item_id != "0":
                ids.append(item_id)
        offset += len(rows)
        try:
            total = int(data.get("count") or 0)
        except (TypeError, ValueError):
            total = 0
        if not rows or (total and offset >= total) or len(rows) < 1000:
            break
    return ids


def _115_list_folder(cookie: str, folder_id: str, timeout: float) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    while True:
        query = urllib.parse.urlencode({
            "aid": "1", "cid": str(folder_id), "limit": "1000", "offset": str(offset),
            "count_folders": "1", "show_dir": "1",
        })
        request = urllib.request.Request(
            "https://webapi.115.com/files?" + query,
            headers={"Cookie": cookie, "User-Agent": UA, "Referer": "https://115.com/"},
        )
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
        if not payload.get("state"):
            raise RuntimeError("115 文件列表读取失败")
        page = [row for row in (payload.get("data") or []) if isinstance(row, dict)]
        rows.extend(page)
        offset += len(page)
        if len(page) < 1000:
            return rows


def _115_item_id(row: dict) -> str:
    return str(row.get("fid") or row.get("cid") or "").strip()


def _115_rename(cookie: str, file_id: str, new_name: str, timeout: float) -> None:
    body = urllib.parse.urlencode({"fid": file_id, "file_name": new_name}).encode("utf-8")
    request = urllib.request.Request(
        "https://webapi.115.com/files/edit", data=body, method="POST",
        headers={
            "Cookie": cookie, "User-Agent": UA, "Referer": "https://115.com/",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8", "replace"))
    if not payload.get("state"):
        raise RuntimeError(str(payload.get("error") or payload.get("errno") or "重命名失败")[:120])


def _115_rename_new_items(cookie: str, items: list[dict], rename_file, timeout: float,
                          path: str = "") -> tuple[int, list[str]]:
    """Recursively rename just-received files; folders keep their names."""
    renamed = 0
    errors: list[str] = []
    for row in items:
        name = str(row.get("n") or "")
        is_folder = str(row.get("fc") or "") == "1" or (not row.get("fid") and bool(row.get("cid")))
        if is_folder:
            try:
                children = _115_list_folder(cookie, _115_item_id(row), timeout)
            except Exception as exc:
                errors.append(f"{name}: {exc}")
                continue
            count, child_errors = _115_rename_new_items(
                cookie, children, rename_file, timeout, f"{path}/{name}" if path else name)
            renamed += count
            errors.extend(child_errors)
            continue
        new_name = rename_file(name, path)
        if not new_name or new_name == name:
            continue
        try:
            _115_rename(cookie, _115_item_id(row), new_name, timeout)
            renamed += 1
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    return renamed, errors


def _115_ensure_folder(cookie: str, parent_id: str, name: str, timeout: float) -> str:
    """目标目录下找同名文件夹，没有就建一个，返回其 cid。"""
    for row in _115_list_folder(cookie, parent_id, timeout):
        if str(row.get("n") or "") == name and (str(row.get("fc") or "") == "1" or row.get("cid")):
            return _115_item_id(row)
    body = urllib.parse.urlencode({"pid": str(parent_id), "cname": name}).encode("utf-8")
    request = urllib.request.Request(
        "https://webapi.115.com/files/add", data=body, method="POST",
        headers={
            "Cookie": cookie, "User-Agent": UA, "Referer": "https://115.com/",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8", "replace"))
    if not payload.get("state"):
        raise RuntimeError(str(payload.get("error") or payload.get("errno") or "建文件夹失败")[:120])
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    cid = str(payload.get("cid") or data.get("cid") or data.get("file_id") or "").strip()
    if cid:
        return cid
    for row in _115_list_folder(cookie, parent_id, timeout):
        if str(row.get("n") or "") == name:
            return _115_item_id(row)
    raise RuntimeError("建文件夹成功但没找到文件夹 ID")


def receive_115_share(cookie: str, share_url: str, password: str, folder_id: str, timeout: float = 60,
                      rename_file=None, wrap_folder_name: str = "") -> dict:
    """把 115 分享顶层全部文件/目录保存到目标目录。重复接收视为已存在。

    wrap_folder_name 非空时先在目标目录套一层同名文件夹（已有则复用），
    分享接收进文件夹里；rename_file(name, folder_path) -> new name or ""
    只改文件夹内的文件，天然隔离存量，重复转存也能补改名。
    """
    code, receive = parse_115_share(share_url, password)
    if not code:
        raise RuntimeError("不是有效的 115 分享链接")
    if not cookie or not folder_id:
        raise RuntimeError("视界未配置 115 Cookie 或转存目录")
    target_id = str(folder_id)
    if wrap_folder_name:
        target_id = _115_ensure_folder(cookie, target_id, wrap_folder_name, timeout)
    file_ids = _115_share_top_ids(cookie, code, receive, timeout)
    if not file_ids:
        raise RuntimeError("115 分享里没有可转存的文件")
    body = urllib.parse.urlencode({
        "share_code": code, "receive_code": receive,
        "file_id": ",".join(file_ids), "cid": target_id,
    }).encode("utf-8")
    request = urllib.request.Request(
        "https://webapi.115.com/share/receive", data=body, method="POST",
        headers={
            "Cookie": cookie, "User-Agent": UA,
            "Referer": "https://115.com/",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"115 转存失败（HTTP {exc.code}）") from exc
    error = str(payload.get("error") or payload.get("message") or "")
    already = not payload.get("state") and ("重复" in error or "已存在" in error)
    if not payload.get("state") and not already:
        raise RuntimeError(f"115 转存失败：{error or payload.get('errno') or '未知错误'}"[:200])
    result = {"ok": True, "already": already, "result": payload}
    if rename_file is not None and wrap_folder_name:
        try:
            items = _115_list_folder(cookie, target_id, timeout)
            renamed, errors = _115_rename_new_items(cookie, items, rename_file, timeout)
            result["renamed"] = renamed
            if errors:
                result["rename_errors"] = errors[:10]
        except Exception as exc:
            result["renamed"] = 0
            result["rename_errors"] = [str(exc)[:200]]
    return result

def _points_value(value) -> int | None:
    if isinstance(value, dict):
        value = value.get("available", value.get("points", value.get("balance")))
    try:
        return max(0, int(value)) if value is not None else None
    except (TypeError, ValueError):
        return None


def _profile(account="", points=None, level="", vip=False) -> dict:
    out = {"account": str(account or "")}
    if points is not None:
        out["points"] = points
    if level:
        out["level"] = str(level)
    if vip:
        out["vip"] = True
    return out


def channel_profile(site: str, params: dict) -> dict:
    """渠道个人信息与积分；失败抛人话错误，调用方按渠道单独展示。"""
    if site == "dian115":
        client = _dian_client(params)
        if not client.has_auth:
            raise RuntimeError("未登录")
        payload = client.call("GET", "/api/portal/me")
        user = payload.get("user") if isinstance(payload.get("user"), dict) else {}
        if not user:
            data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
            user = data.get("user") if isinstance(data.get("user"), dict) else data
        return _profile(
            user.get("nickname") or user.get("username") or user.get("email") or client.email,
            _points_value(user.get("points")),
            user.get("role") or "",
            bool(user.get("vip")),
        )
    if site == "hdhaven":
        if not _cookie(params, "hdhaven_cookie"):
            raise RuntimeError("未拿到登录态，点这里登录或改填 Cookie")
        payload = _hdhaven_call(params, "GET", "/api/auth/me")
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        level = data.get("level") if isinstance(data.get("level"), dict) else {}
        return _profile(
            data.get("nickname") or data.get("username") or data.get("email")
            or params.get("hdhaven_username"),
            _points_value(data.get("points")),
            "VIP" if data.get("is_member") else (level.get("name") or level.get("key") or ""),
            bool(data.get("is_member")),
        )
    if site == "gying":
        from . import gying
        return gying.profile(_cookie(params, "gying_cookie"))
    if site == "re0":
        if _re0_open_configured(params):
            me = re0_me(params)
            vip = bool(me.get("is_vip") or me.get("is_active_vip"))
            return _profile(
                me.get("nickname") or me.get("username") or me.get("name") or me.get("email"),
                _points_value(me.get("points", me.get("balance", me.get("score")))),
                "VIP" if vip else "", vip,
            )
        cookie = _cookie(params, "re0_cookie")
        if not cookie:
            raise RuntimeError("未登录")
        page = _re0_fetch_page(cookie, "/")
        if "<title>登录" in page:
            raise RuntimeError("Re0 登录已失效，请重新登录")
        decoded = page.replace('\\"', '"')
        points = None
        match = re.search(r'"user_meta"\s*:\s*\{[^}]*"points"\s*:\s*(\d+)', decoded)
        if match:
            points = int(match.group(1))
        head = decoded[:match.start()] if match else decoded
        account = ""
        for field in ("nickname", "username"):
            found = re.findall(rf'"{field}"\s*:\s*"([^"]*)"', head)
            if found and found[-1]:
                account = found[-1]
                break
        vip = bool(re.search(r'"is_(?:active_)?vip"\s*:\s*true', head))
        return _profile(account or params.get("re0_username"), points,
                        "VIP" if vip else "", vip)
    raise RuntimeError(f"未知渠道 {site}")


def verify_channel(site: str, params: dict) -> dict:
    """弹窗登录验证：成功返回账号信息与积分，失败抛人话错误。"""
    if site == "dian115" and not _dian_client(params).has_auth:
        raise RuntimeError("请填写 dian115 邮箱和密码")
    if site == "hdhaven" and not _cookie(params, "hdhaven_cookie"):
        raise RuntimeError("hdhaven 未拿到登录态，请重试或改用 Cookie")
    if site == "re0" and not re0_configured(params):
        raise RuntimeError("请填写 Re0 用户名和密码，或改填 Cookie")
    if site == "gying" and not _cookie(params, "gying_cookie") \
            and not str(params.get("gying_username") or "").strip():
        raise RuntimeError("请填写观影账号密码")
    if site not in ("dian115", "hdhaven", "re0", "gying"):
        raise RuntimeError(f"未知渠道 {site}")
    return channel_profile(site, params)


CHANNEL_KEYS = {
    "dian115": ["dian115_email", "dian115_password", "dian115_cookie"],
    "hdhaven": ["hdhaven_username", "hdhaven_password", "hdhaven_cookie",
                "hdhaven_turnstile_solver_url", "hdhaven_turnstile_solver_key"],
    "re0": ["re0_username", "re0_password", "re0_cookie",
            "re0_client_secret", "re0_access_token", "re0_refresh_token"],
    "gying": ["gying_username", "gying_password", "gying_cookie"],
}


def channel_enabled(params: dict, site: str) -> bool:
    """渠道开关:缺省开;显式 false/0/off 才停用,凭据保留。"""
    value = params.get(f"{site}_enabled")
    if value is None or value == "":
        return True
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {"false", "0", "off", "no"}
