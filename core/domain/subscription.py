"""订阅判定纯规则：自动转存只认已订阅 TMDB 编号。"""
from __future__ import annotations
from typing import Iterable

MANUAL_SOURCES = frozenset({"manual", "telegram"})

def transfer_allowed(source: str, tmdb_id: int, subscribed_ids: Iterable[int]) -> tuple[bool, str]:
    if source in MANUAL_SOURCES:
        return True, ""
    if tmdb_id <= 0 or tmdb_id not in set(subscribed_ids):
        return False, "该 TMDB 版本未订阅，不自动转存"
    return True, ""
