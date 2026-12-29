"""网盘与媒体库端口。"""
from __future__ import annotations
from typing import Any, Protocol, runtime_checkable

@runtime_checkable
class DrivePort(Protocol):
    name: str
    async def save_share(self, share_url: str, target_dir: str) -> dict[str, Any]: ...
    async def list_dir(self, path: str) -> list[dict[str, Any]]: ...

@runtime_checkable
class LibraryPort(Protocol):
    name: str
    async def missing_episodes(self, media_type: str, tmdb_id: int) -> dict[str, Any]: ...
