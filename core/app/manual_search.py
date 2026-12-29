"""手动搜索转存用例（P1）：四渠道聚合搜索 + 手动转存分发。

只依赖 ports：渠道、下载器、网盘都由适配器注入。
规矩：单渠道失败不拖垮其它（错误按渠道返回）；停用渠道不搜；
手动转存不受订阅/积分上限限制（积分只在解锁时如实花掉）。
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from core.ports.channel import ChannelPort, ChannelSearchRequest, ResourceItem
from core.ports.drive import DrivePort
from core.ports.transfer import DownloaderPort

logger = logging.getLogger(__name__)

# MP 版落点：115 转存进 MP 目录监控的转存目录，夸克下到 Gopeed 交接目录。
DEFAULT_115_TARGET = "/Alist/影视/MP/转存"
DEFAULT_QUARK_PATH = "/app/Downloads/mp-incoming"


class ManualSearchService:
    def __init__(self, channels: dict[str, ChannelPort],
                 downloader: DownloaderPort, drive: DrivePort,
                 target_115: str = DEFAULT_115_TARGET,
                 quark_path: str = DEFAULT_QUARK_PATH):
        self._channels = channels
        self._downloader = downloader
        self._drive = drive
        self._target_115 = target_115
        self._quark_path = quark_path

    def search(self, request: ChannelSearchRequest) -> dict[str, Any]:
        active = {name: ch for name, ch in self._channels.items() if ch.enabled()}
        results: dict[str, Any] = {}
        items: list[dict[str, Any]] = []

        def run(name: str, channel: ChannelPort):
            try:
                found = channel.search(request)
                return name, {"ok": True, "count": len(found)}, found
            except Exception as exc:  # 单渠道失败隔离，原因如实返回
                logger.warning("渠道搜索失败 channel=%s error=%s", name, exc)
                return name, {"ok": False, "error": str(exc)[:300]}, []

        if active:
            with ThreadPoolExecutor(max_workers=len(active)) as pool:
                for name, status, found in pool.map(lambda kv: run(*kv), active.items()):
                    results[name] = status
                    items.extend(item.to_dict() for item in found)
        for name in self._channels:
            results.setdefault(name, {"ok": False, "error": "渠道已停用"})
        return {"items": items, "channels": results}

    def transfer(self, item: ResourceItem, request: ChannelSearchRequest) -> dict[str, Any]:
        """手动转存一条资源：未解锁先解锁，再按网盘分发。"""
        if not item.unlocked or not item.share_url:
            channel = self._channels.get(item.source)
            if channel is None:
                raise RuntimeError(f"未知渠道 {item.source}")
            if not item.ref:
                raise RuntimeError("资源未解锁且缺少解锁引用")
            item = channel.unlock(item.ref, request, item.points or 0)
        if item.provider == "115":
            result = self._drive.save_share(item.share_url, item.password,
                                            self._target_115)
            return {"ok": True, "provider": "115", "title": item.title,
                    "target": self._target_115, **result}
        if item.provider == "夸克":
            task_id = self._downloader.submit_share(
                item.share_url, item.title or "夸克资源", self._quark_path)
            return {"ok": True, "provider": "夸克", "title": item.title,
                    "target": self._quark_path, "task_id": task_id}
        raise RuntimeError(f"不支持的网盘类型: {item.provider or '未知'}（只转 115/夸克）")
