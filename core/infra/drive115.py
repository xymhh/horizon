"""115 DrivePort 实现（Cookie 通道）。

查实（P1 调研）：115 分享转存只有网页 Cookie 接口（webapi.115.com/share/receive），
官方 OpenAPI 与 MP 的 u115 存储（OAuth token）都没有分享接收能力。
所以转存凭据是 115 Cookie，由适配器注入；目标目录按路径逐级解析目录 ID。
"""
from __future__ import annotations

from typing import Any, Callable

from .channels import sites


class Cookie115Drive:
    name = "115"

    def __init__(self, cookie_provider: Callable[[], str]):
        self._cookie_provider = cookie_provider

    def _resolve_folder_id(self, cookie: str, target_path: str) -> str:
        parts = [p for p in target_path.strip("/").split("/") if p]
        folder_id = "0"
        for part in parts:
            rows = sites._115_list_folder(cookie, folder_id, 30)
            match = next((row for row in rows
                          if str(row.get("n") or row.get("name") or "") == part
                          and (str(row.get("fc") or "") == "1"
                               or (not row.get("fid") and bool(row.get("cid"))))), None)
            if match is None:
                raise RuntimeError(f"115 目标目录不存在: {target_path}（缺 {part}）")
            folder_id = sites._115_item_id(match)
            if not folder_id:
                raise RuntimeError(f"115 目录解析失败: {target_path}")
        return folder_id

    def save_share(self, share_url: str, password: str,
                   target_path: str) -> dict[str, Any]:
        cookie = (self._cookie_provider() or "").strip()
        if not cookie:
            raise RuntimeError("未配置 115 Cookie：MP 的 115 存储是 OAuth 登录，"
                               "没有分享转存能力，请在插件设置里填 115 Cookie")
        folder_id = self._resolve_folder_id(cookie, target_path)
        result = sites.receive_115_share(cookie, share_url, password, folder_id)
        return {"ok": bool(result.get("ok")), "already": bool(result.get("already")),
                "target_path": target_path}
