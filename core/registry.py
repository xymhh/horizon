"""扩展点注册表：渠道/下载器/上传器/识别器/通知按名登记，编排代码按名取用。

新增实现只需实现对应端口并在组装处 register 一行，不改编排代码、不加 if-else。
"""
from __future__ import annotations
from typing import Any, Generic, TypeVar

T = TypeVar("T")

class Registry(Generic[T]):
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._items: dict[str, T] = {}

    def register(self, name: str, item: T) -> T:
        if name in self._items:
            raise ValueError(f"{self.kind} 注册表重复登记: {name}")
        self._items[name] = item
        return item

    def get(self, name: str) -> T:
        try:
            return self._items[name]
        except KeyError:
            raise KeyError(f"{self.kind} 未登记: {name}（已登记: {sorted(self._items)}）") from None

    def names(self) -> list[str]:
        return sorted(self._items)

    def __contains__(self, name: str) -> bool:
        return name in self._items

channels: Registry[Any] = Registry("渠道")
downloaders: Registry[Any] = Registry("下载器")
uploaders: Registry[Any] = Registry("上传器")
identifiers: Registry[Any] = Registry("识别器")
notifiers: Registry[Any] = Registry("通知")
