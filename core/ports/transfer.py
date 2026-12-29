"""下载器/上传器端口。编排代码只依赖端口，不写死 Gopeed/CD2。"""
from __future__ import annotations
from typing import Any, Protocol, runtime_checkable

@runtime_checkable
class DownloaderPort(Protocol):
    name: str
    async def submit(self, source_url: str, name: str, download_path: str | None = None) -> str: ...
    async def list_tasks(self) -> list[dict[str, Any]]: ...

@runtime_checkable
class UploaderPort(Protocol):
    name: str
    async def upload(self, local_path: str, destination: str) -> dict[str, Any]: ...
    async def list_uploads(self) -> list[dict[str, Any]]: ...
