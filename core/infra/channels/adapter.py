"""四渠道 ChannelPort 实现：包装 sites/gying 现有站点函数，归一化为 ResourceItem。

凭据由适配器通过 params_provider 注入（独立版读凭据文件，MP 版读插件配置），
本模块不读文件、不读环境变量。登录失效等错误原样抛 RuntimeError，编排层隔离。
"""
from __future__ import annotations

import re
from typing import Any, Callable

from core.domain.task import supported_share_url
from core.ports.channel import ChannelSearchRequest, ResourceItem

from . import gying, sites

CHANNEL_LABELS = {"gying": "观影", "re0": "Re0", "dian115": "dian115", "hdhaven": "hdhaven"}
CHANNEL_NAMES = tuple(CHANNEL_LABELS)


def _points(row: dict[str, Any]) -> int | None:
    for key in ("unlock_points", "points", "cost_points", "required_points"):
        value = row.get(key)
        if value is not None:
            try:
                return max(0, int(value))
            except (TypeError, ValueError):
                pass
    match = re.search(r"需(\d+)积分", str(row.get("remark") or ""))
    return int(match.group(1)) if match else None


def normalize_row(source: str, row: dict[str, Any]) -> ResourceItem:
    remark = str(row.get("remark") or "")
    share_url = str(row.get("share_url") or row.get("url") or "")
    provider = supported_share_url(share_url)
    if not provider and str(row.get("pan_type") or "") in {"115", "quark", "夸克"}:
        provider = "夸克" if str(row.get("pan_type")) in {"quark", "夸克"} else "115"
    if not provider:
        provider = str(row.get("provider") or "")
    ref_match = re.search(r"horizon-ref=([^\s·]+)", remark)
    ref = str(row.get("ref") or row.get("slug") or (ref_match.group(1) if ref_match else ""))
    points = _points(row)
    unlocked = bool(provider and share_url) and (
        "已解锁" in remark or points == 0 or bool(row.get("unlocked"))
        or source == "gying")
    return ResourceItem(
        source=source,
        title=str(row.get("title") or row.get("name") or "未命名资源"),
        provider=provider,
        share_url=share_url if provider else "",
        password=str(row.get("password") or row.get("access_code") or ""),
        size=str(row.get("size") or row.get("share_size") or row.get("total_size_human") or ""),
        points=points,
        unlocked=unlocked,
        ref=ref,
        page_url=str(row.get("page_url") or ("" if provider else share_url)),
        remark=remark,
    )


class SiteChannel:
    """单渠道端口实现；params_provider() 返回该渠道凭据 dict。"""

    def __init__(self, name: str, params_provider: Callable[[], dict[str, Any]]):
        if name not in CHANNEL_LABELS:
            raise ValueError(f"未知渠道 {name}")
        self.name = name
        self.label = CHANNEL_LABELS[name]
        self._params_provider = params_provider

    def _params(self) -> dict[str, Any]:
        return self._params_provider() or {}

    def enabled(self) -> bool:
        return sites.channel_enabled(self._params(), self.name)

    def search(self, request: ChannelSearchRequest) -> list[ResourceItem]:
        params = self._params()
        if self.name == "re0":
            rows = sites.re0_search(params, request.media_type, request.tmdb_id)
        elif self.name == "gying":
            cookie = str(params.get("gying_cookie") or "").strip()
            if not cookie:
                username = str(params.get("gying_username") or "").strip()
                password = str(params.get("gying_password") or "")
                if not (username and password):
                    raise RuntimeError("观影未配置：请在插件设置里填账号密码")
                cookie = gying.login(username, password)
            rows = gying.search_resources(cookie, request.title, request.year,
                                          request.media_type)
        else:
            rows = sites.search_site(self.name, request.media_type, request.tmdb_id,
                                     params, request.title, request.year)
        return [normalize_row(self.name, row) for row in rows if isinstance(row, dict)]

    def unlock(self, ref: str, request: ChannelSearchRequest,
               declared_points: int = 0) -> ResourceItem:
        params = self._params()
        if self.name == "re0":
            row = sites.re0_unlock(params, ref)
            item = normalize_row(self.name, {**row, "title": request.title or "Re0 资源"})
        elif self.name == "gying":
            raise RuntimeError("观影资源无需解锁，搜索结果可直接转存")
        else:
            row = sites.unlock_site(self.name, ref, declared_points,
                                    request.media_type, request.tmdb_id, params)
            item = normalize_row(self.name, row)
        if not item.share_url:
            raise RuntimeError(f"{self.label} 解锁后没有返回可转存链接")
        item.unlocked = True
        return item


def build_channels(params_provider: Callable[[str], dict[str, Any]]) -> dict[str, SiteChannel]:
    """按渠道名组装四渠道；params_provider(site) 由适配器提供凭据。"""
    return {name: SiteChannel(name, lambda n=name: params_provider(n))
            for name in CHANNEL_NAMES}
