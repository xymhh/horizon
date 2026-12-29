"""下载/上传队列条目的时间解析与归一化，自 backend/main.py 原样迁入。"""
from __future__ import annotations

import re
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def queue_status(item: dict[str, Any]) -> str:
    status = str(item.get("status", "")).strip().lower()
    aliases = {"queued": "pending_download", "pending": "pending_download", "waiting": "pending_download", "error": "failed", "completed": "done", "success": "done", "finished": "done"}
    return aliases.get(status, status or "pending_download")


def parse_task_time(value: Any) -> str:
    if value is None or value == "": return ""
    try:
        if isinstance(value, (int, float)):
            number = float(value)
            if number > 10_000_000_000: number /= 1000
            return datetime.fromtimestamp(number, timezone.utc).isoformat()
        text = str(value).strip()
        if text.isdigit():
            return parse_task_time(int(text))
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None: parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError, OSError):
        return ""


def queue_item_time(item: dict[str, Any]) -> str:
    for key in ("created_at", "createdAt", "create_time", "createTime", "added_at", "addedAt", "queued_at", "queuedAt", "started_at", "startedAt", "updated_at", "updatedAt", "finished_at", "finishedAt", "completed_at", "completedAt", "time", "timestamp"):
        parsed = parse_task_time(item.get(key))
        if parsed: return parsed
    return ""


def normalize_queue_item(item: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(item)
    if item.get("_task_type") == "match_confirmation":
        normalized["status"] = "waiting"
    else:
        normalized["status"] = "pending_download" if str(item.get("status") or "").casefold() == "waiting" else queue_status(item)
    normalized["task_time"] = queue_item_time(item) or parse_task_time(item.get("task_time"))
    return normalized


def gopeed_reconciliation_name(task_id: str, planned_name: str) -> str:
    """Download filename in the shared horizon directory.

    The unique [horizon-<task_id>] tag prevents same-name collisions and
    identifies the Gopeed task for reconciliation. It is stripped when the
    file is renamed to its final media name before upload.
    """
    planned = Path(str(planned_name or "download"))
    marker = re.sub(r"[^A-Za-z0-9_-]", "", str(task_id))
    return f"{planned.stem} [horizon-{marker}]{planned.suffix}"


def task_center_group(item: dict[str, Any]) -> str:
    status = queue_status(item)
    if status == "failed":
        return "failed"
    if status in {"uploading", "pending_upload"} or item.get("_kind") == "upload":
        return "upload"
    if status in {"downloading", "pending_download", "pending_reconciliation", "ready", "wait", "pause", "paused", "running"}:
        return "download"
    return ""


def is_quark_share_url(value: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(value)
    except ValueError:
        return False
    host = (parsed.hostname or "").casefold()
    return parsed.scheme == "https" and (host == "pan.quark.cn" or host.endswith(".quark.cn")) and bool(re.match(r"^/s/[^/]+", parsed.path))


def supported_share_url(url: str) -> str:
    """只保留夸克/115 分享，返回网盘名；其它网盘/磁力/外链返回空。"""
    url = str(url or "")
    if "pan.quark.cn/s/" in url:
        return "夸克"
    if "115.com/s/" in url or "115cdn.com/s/" in url or "anxia.com/s/" in url:
        return "115"
    return ""


def normalize_115_upload_state(item: dict[str, Any]) -> tuple[str, str]:
    raw_name = str(item.get("n") or item.get("name") or item.get("file_name") or "").strip()
    uploading_marker = "**..uploading"
    name = raw_name[:-len(uploading_marker)] if raw_name.casefold().endswith(uploading_marker) else raw_name
    icon = str(item.get("ico") or item.get("status") or "").casefold()
    if raw_name.casefold().endswith(uploading_marker) or icon == "uploading" or "uploading" in icon:
        return name, "uploading"
    if icon in {"error", "failed", "fail"}:
        return name, "failed"
    return name, "done"
