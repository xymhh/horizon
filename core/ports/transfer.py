"""下载器/上传器端口。编排代码只依赖端口，不写死 Gopeed/CD2。

P1 收窄：夸克分享下载统一走 DownloaderPort.submit_share，
实现负责解析分享并建任务，编排只给链接、名称和落盘目录。
"""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class DownloaderPort(Protocol):
    name: str

    def submit_share(self, share_url: str, name: str,
                     download_path: str | None = None) -> str:
        """提交分享下载，返回下载器任务 ID。"""
        ...

    def list_tasks(self) -> list[dict[str, Any]]: ...


@runtime_checkable
class UploaderPort(Protocol):
    name: str

    async def upload(self, local_path: str, destination: str) -> dict[str, Any]: ...

    async def list_uploads(self) -> list[dict[str, Any]]: ...
