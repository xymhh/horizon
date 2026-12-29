"""视界 Horizon MP 插件版（P1：四渠道手动搜索转存）。

只走官方 app.sdk：配置/数据/通知/宿主设置都经 sdk，不写 MP 数据库，
不 import MP 内部非 sdk 模块。业务在共享 core（打包为 horizon_core），
本文件只做宿主翻译：表单、页面、API 端点。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from app.sdk.plugin import _PluginBase

try:
    from .adapter import (ChannelSearchRequest, ResourceItem, build_service,
                          masked_config)
except ImportError:  # 本地测试直接加载文件时
    from adapter import (ChannelSearchRequest, ResourceItem, build_service,
                         masked_config)  # type: ignore

logger = logging.getLogger(__name__)

DEFAULT_CONFIG: Dict[str, Any] = {
    "enabled": False,
    # 渠道账号（宿主没有的才填；115 存储/TMDB 读宿主，见状态页）
    "gying_username": "", "gying_password": "", "gying_cookie": "", "gying_enabled": True,
    "re0_username": "", "re0_password": "", "re0_cookie": "",
    "re0_client_secret": "", "re0_access_token": "", "re0_refresh_token": "",
    "re0_enabled": True,
    "dian115_email": "", "dian115_password": "", "dian115_cookie": "",
    "dian115_enabled": True,
    "hdhaven_username": "", "hdhaven_password": "", "hdhaven_cookie": "",
    "hdhaven_enabled": False,
    "max_unlock_points": 0,
    # 115 分享转存只有 Cookie 通道，MP 的 115 存储是 OAuth 无此能力，故单独填
    "pan115_cookie": "",
    "target_115": "/Alist/影视/MP/转存",
    "gopeed_url": "http://gopeed:9999", "gopeed_token": "",
    "quark_path": "/app/Downloads/mp-incoming",
    "cd2_url": "clouddrive2:19798",
    # 手动搜索（填好保存即搜一次，结果在插件详情页）
    "search_title": "", "search_year": "", "search_tmdb_id": 0,
    "search_media_type": "tv", "search_once": False,
}


def _field(model: str, label: str, cols: int = 6, password: bool = False,
           hint: str = "") -> Dict[str, Any]:
    props: Dict[str, Any] = {"model": model, "label": label}
    if password:
        props["type"] = "password"
    if hint:
        props["hint"] = hint
        props["persistent-hint"] = True
    return {"component": "VCol", "props": {"cols": 12, "md": cols},
            "content": [{"component": "VTextField", "props": props}]}


def _switch(model: str, label: str) -> Dict[str, Any]:
    return {"component": "VCol", "props": {"cols": 6, "md": 3},
            "content": [{"component": "VSwitch",
                         "props": {"model": model, "label": label}}]}


def _section(title: str, fields: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"component": "VCard", "props": {"class": "mb-4"}, "content": [
        {"component": "VCardTitle", "text": title},
        {"component": "VCardText", "content": [
            {"component": "VRow", "content": fields}]}]}


class Horizon(_PluginBase):
    plugin_name = "视界 Horizon"
    plugin_desc = "四渠道（观影/Re0/dian115/hdhaven）聚合搜索，115 转存与夸克下载进 MP 整理链。"
    plugin_icon = "icon.png"
    plugin_version = "0.1.0"
    plugin_author = "xymhh"
    author_url = "https://github.com/xymhh/horizon"
    plugin_config_prefix = "horizon_"
    plugin_order = 50
    auth_level = 1

    def __init__(self) -> None:
        super().__init__()
        self._config: Dict[str, Any] = dict(DEFAULT_CONFIG)

    # ---- 宿主契约 ----
    def init_plugin(self, config: Optional[Dict[str, Any]] = None) -> None:
        self._config = {**DEFAULT_CONFIG, **(config or {})}
        if self._config.get("search_once"):
            self._config["search_once"] = False
            try:
                self._run_search()
            except Exception as exc:
                logger.warning("视界手动搜索失败: %s", exc)
                self.save_data("last_search", {"items": [], "channels": {},
                                               "error": str(exc)[:300]})
            self.update_config(self._config)

    def get_state(self) -> bool:
        return bool(self._config.get("enabled"))

    def stop_service(self) -> None:
        pass

    def get_api(self) -> List[Dict[str, Any]]:
        return [
            {"path": "/search", "endpoint": self.api_search, "methods": ["POST"],
             "auth": "bear", "summary": "四渠道聚合搜索"},
            {"path": "/transfer", "endpoint": self.api_transfer, "methods": ["POST"],
             "auth": "bear", "summary": "手动转存一条资源"},
            {"path": "/status", "endpoint": self.api_status, "methods": ["GET"],
             "auth": "bear", "summary": "渠道与宿主配置状态（脱敏）"},
        ]

    def get_form(self) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        form = [{"component": "VForm", "content": [
            _section("启用与手动搜索", [
                _switch("enabled", "启用插件"),
                _field("search_title", "片名", 6),
                _field("search_year", "年份", 3),
                _field("search_tmdb_id", "TMDB 编号", 3,
                       hint="Re0/dian115/hdhaven 按编号搜，观影按片名搜"),
                {"component": "VCol", "props": {"cols": 6, "md": 3}, "content": [
                    {"component": "VSelect", "props": {
                        "model": "search_media_type", "label": "类型",
                        "items": [{"title": "电视剧", "value": "tv"},
                                  {"title": "电影", "value": "movie"}]}}]},
                _switch("search_once", "保存后立即搜索一次"),
            ]),
            _section("观影 GYING", [
                _switch("gying_enabled", "启用"),
                _field("gying_username", "账号"), _field("gying_password", "密码", 6, True),
            ]),
            _section("Re0", [
                _switch("re0_enabled", "启用"),
                _field("re0_username", "账号"), _field("re0_password", "密码", 6, True),
                _field("re0_cookie", "Cookie（账号登录失效时兜底）", 12, True),
            ]),
            _section("dian115", [
                _switch("dian115_enabled", "启用"),
                _field("dian115_email", "邮箱"), _field("dian115_password", "密码", 6, True),
            ]),
            _section("hdhaven", [
                _switch("hdhaven_enabled", "启用"),
                _field("hdhaven_username", "账号"), _field("hdhaven_password", "密码", 6, True),
                _field("hdhaven_cookie", "Cookie（人机验证时兜底）", 12, True),
            ]),
            _section("转存与下载", [
                _field("pan115_cookie", "115 Cookie", 12, True,
                       hint="分享转存只有 Cookie 通道；MP 的 115 存储是 OAuth 登录，无分享转存能力"),
                _field("target_115", "115 转存目录", 12),
                _field("gopeed_url", "Gopeed 地址"), _field("gopeed_token", "Gopeed 令牌", 6, True),
                _field("quark_path", "夸克下载目录（Gopeed 内路径）", 12),
                _field("cd2_url", "CD2 地址（P2 起用）"),
                _field("max_unlock_points", "自动解锁积分上限（0=手动不限）", 6),
            ]),
        ]}]
        return form, dict(DEFAULT_CONFIG)

    def get_page(self) -> List[Dict[str, Any]]:
        last = self.get_data("last_search") or {}
        items = last.get("items") or []
        rows: List[Dict[str, Any]] = []
        channels = last.get("channels") or {}
        status_text = "；".join(
            f"{name}: {'正常' if s.get('ok') else s.get('error', '失败')}"
            for name, s in channels.items()) or "尚未搜索，在插件设置里填片名/TMDB 编号并勾选立即搜索"
        rows.append({"component": "VAlert",
                     "props": {"type": "info", "class": "mb-4"}, "text": status_text})
        for item in items[:50]:
            label = (f"[{item.get('source')}] {item.get('title')} "
                     f"{item.get('provider') or ''} {item.get('size') or ''} "
                     f"{'需' + str(item['points']) + '积分' if item.get('points') else ''}")
            rows.append({"component": "VCard", "props": {"class": "mb-2"}, "content": [
                {"component": "VCardText", "text": label},
                {"component": "VCardActions", "content": [
                    {"component": "VBtn", "props": {"variant": "tonal"},
                     "text": "转存",
                     "events": {"click": {
                         "api": "plugin/Horizon/transfer", "method": "post",
                         "params": {"item": item}}}}]}]})
        return rows

    # ---- 业务端点（只翻译，业务在 core） ----
    def _request(self, body: Dict[str, Any]) -> ChannelSearchRequest:
        return ChannelSearchRequest(
            media_type=str(body.get("media_type") or "tv"),
            tmdb_id=int(body.get("tmdb_id") or 0),
            title=str(body.get("title") or ""),
            year=str(body.get("year") or ""),
        )

    def _run_search(self, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        body = body or {
            "media_type": self._config.get("search_media_type"),
            "tmdb_id": self._config.get("search_tmdb_id"),
            "title": self._config.get("search_title"),
            "year": self._config.get("search_year"),
        }
        result = build_service(self._config).search(self._request(body))
        self.save_data("last_search", result)
        return result

    def api_search(self, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._run_search(body or {})

    def api_transfer(self, body: Dict[str, Any]) -> Dict[str, Any]:
        body = body or {}
        raw = body.get("item") or {}
        item = ResourceItem(
            source=str(raw.get("source") or ""), title=str(raw.get("title") or ""),
            provider=str(raw.get("provider") or ""),
            share_url=str(raw.get("share_url") or ""),
            password=str(raw.get("password") or ""),
            points=raw.get("points"), unlocked=bool(raw.get("unlocked")),
            ref=str(raw.get("ref") or ""),
        )
        request = self._request({**body, "title": item.title})
        try:
            result = build_service(self._config).transfer(item, request)
        except Exception as exc:
            logger.warning("视界手动转存失败: %s", exc)
            return {"ok": False, "error": str(exc)[:300]}
        self.post_message(title="视界转存完成",
                          text=f"{result.get('title')} → {result.get('target')}")
        return result

    def api_status(self) -> Dict[str, Any]:
        host: Dict[str, Any] = {}
        try:
            from app.sdk.config import settings
            host["tmdb_configured"] = bool(getattr(settings, "TMDB_API_KEY", ""))
        except Exception:
            host["tmdb_configured"] = False
        try:
            from app.sdk.services import StorageHelper
            storages = StorageHelper.get_storagies()
            host["u115_storage"] = any(s.type == "u115" for s in storages)
        except Exception:
            host["u115_storage"] = False
        return {"enabled": self.get_state(), "host": host,
                "config": masked_config(self._config)}
