"""网盘与媒体库端口。"""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class DrivePort(Protocol):
    """115 分享转存端口：把分享保存到网盘内目标路径。"""

    name: str

    def save_share(self, share_url: str, password: str,
                   target_path: str) -> dict[str, Any]: ...


@runtime_checkable
class LibraryPort(Protocol):
    name: str

    async def missing_episodes(self, media_type: str, tmdb_id: int) -> dict[str, Any]: ...
