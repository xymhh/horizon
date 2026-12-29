"""资源渠道与识别器端口。新增渠道/识别方式实现对应端口并登记注册表，不改编排代码。

P1 收窄：渠道搜索/解锁统一走 ChannelPort，跨层只传 DTO，不传渠道原始 dict。
渠道实现是同步阻塞调用（站点 HTTP），编排层负责放线程池，端口不假装 async。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class ChannelSearchRequest:
    media_type: str  # movie / tv
    tmdb_id: int = 0
    title: str = ""
    year: str = ""


@dataclass
class ResourceItem:
    source: str  # 渠道名 gying/re0/dian115/hdhaven
    title: str
    provider: str = ""  # 115 / 夸克 / ""
    share_url: str = ""
    password: str = ""
    size: str = ""
    points: int | None = None
    unlocked: bool = False
    ref: str = ""  # 渠道内解锁引用（未解锁时用）
    page_url: str = ""
    remark: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source, "title": self.title, "provider": self.provider,
            "share_url": self.share_url, "password": self.password, "size": self.size,
            "points": self.points, "unlocked": self.unlocked, "ref": self.ref,
            "page_url": self.page_url, "remark": self.remark,
        }


@runtime_checkable
class ChannelPort(Protocol):
    name: str
    label: str

    def enabled(self) -> bool: ...

    def search(self, request: ChannelSearchRequest) -> list[ResourceItem]: ...

    def unlock(self, ref: str, request: ChannelSearchRequest,
               declared_points: int = 0) -> ResourceItem: ...


@runtime_checkable
class IdentifierPort(Protocol):
    name: str

    async def identify(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]: ...
