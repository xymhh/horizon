"""去重纯规则：Emby 已有集不重复下载；同集保留大文件。"""
from __future__ import annotations
from typing import Iterable

def episode_already_in_library(season: int, episode: int, missing: Iterable[tuple[int, int]]) -> bool:
    return (season or 1, episode) not in set(missing)

def keep_larger(existing_size: int, candidate_size: int) -> bool:
    """候选文件更大才值得替换/等待比较。"""
    return candidate_size > existing_size
