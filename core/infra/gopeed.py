"""Gopeed DownloaderPort 实现：夸克分享解析 + 建任务。

与独立版 download 用例同一条 Gopeed API 链路（/api/v1/resolve → /api/v1/tasks），
同步 httpx 调用，编排层放线程池。令牌由适配器注入，不进日志。
"""
from __future__ import annotations

import logging
import urllib.parse
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class GopeedDownloader:
    name = "gopeed"

    def __init__(self, base_url: str, token: str = "",
                 default_path: str = "/app/Downloads/mp-incoming"):
        self._base = base_url.rstrip("/")
        self._token = token
        self._default_path = default_path

    def _request(self, method: str, path: str, payload: Any = None,
                 timeout: float = 60) -> Any:
        headers = {"X-Api-Token": self._token} if self._token else {}
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.request(method, f"{self._base}{path}",
                                          headers=headers, json=payload)
        except httpx.HTTPError as exc:
            raise RuntimeError(f"无法连接 Gopeed（{type(exc).__name__}）") from exc
        if response.status_code >= 400:
            raise RuntimeError(f"Gopeed {method} {path} 返回 HTTP {response.status_code}")
        if not response.content:
            return {}
        try:
            result = response.json()
        except ValueError as exc:
            raise RuntimeError("Gopeed 返回数据格式无效") from exc
        if isinstance(result, dict) and "code" in result:
            if int(result.get("code") or 0) != 0:
                raise RuntimeError(
                    f"Gopeed API 失败: {str(result.get('msg') or '未知错误')[:200]}")
            return result.get("data") if "data" in result else result
        return result

    def submit_share(self, share_url: str, name: str,
                     download_path: str | None = None) -> str:
        resolved = self._request("POST", "/api/v1/resolve",
                                 {"req": {"url": share_url}}, timeout=300)
        layers = [resolved]
        if isinstance(resolved, dict) and isinstance(resolved.get("data"), dict):
            layers.append(resolved["data"])
        rid = next((str(layer.get("id") or layer.get("rid") or "").strip()
                    for layer in layers if isinstance(layer, dict)
                    and (layer.get("id") or layer.get("rid"))), "")
        if not rid:
            raise RuntimeError("Gopeed 解析夸克分享未返回 ID，无法创建下载任务")
        try:
            result = self._request("POST", "/api/v1/tasks", {
                "rid": rid,
                "opts": {"name": name, "path": download_path or self._default_path},
            }, timeout=30)
        except Exception:
            try:
                self._request("DELETE",
                              f"/api/v1/resolve/{urllib.parse.quote(rid, safe='')}",
                              timeout=15)
            except Exception:
                pass
            raise
        task_id = ""
        if isinstance(result, dict):
            task_id = str(result.get("id") or result.get("taskId") or "")
        elif isinstance(result, str):
            task_id = result
        if not task_id:
            raise RuntimeError("Gopeed 没有返回任务 ID")
        logger.info("Gopeed 夸克任务已创建 name=%s", name)
        return task_id

    def list_tasks(self) -> list[dict[str, Any]]:
        result = self._request("GET", "/api/v1/tasks", timeout=15)
        if isinstance(result, dict):
            result = result.get("data") or []
        return [row for row in result if isinstance(row, dict)] if isinstance(result, list) else []
