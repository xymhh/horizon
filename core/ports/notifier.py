"""通知端口。业务代码不直接发 TG/微信。"""
from __future__ import annotations
from typing import Protocol, runtime_checkable

@runtime_checkable
class NotifierPort(Protocol):
    name: str
    async def notify(self, title: str, body: str) -> None: ...
