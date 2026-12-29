"""资源渠道与识别器端口。新增渠道/识别方式实现对应端口并登记注册表，不改编排代码。"""
from __future__ import annotations
from typing import Any, Protocol, runtime_checkable

@runtime_checkable
class ChannelPort(Protocol):
    name: str
    async def search(self, query: dict[str, Any]) -> list[dict[str, Any]]: ...
    async def transfer(self, resource: dict[str, Any], target: str) -> dict[str, Any]: ...

@runtime_checkable
class IdentifierPort(Protocol):
    name: str
    async def identify(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]: ...
