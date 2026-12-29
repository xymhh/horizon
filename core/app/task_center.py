"""task_center（core/app 用例服务，P0.5 从 backend/main.py 下沉，行为零变化）。"""
from __future__ import annotations

import asyncio
import glob
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time
import unicodedata
import urllib.parse
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


class TaskCenterMixin:
    def task_wait_info(self, item: dict[str, Any]) -> dict[str, str]:
        """Why a queued task has not started, in words the task page can show.

        An auto transfer first sits in the compare pool for five minutes so a
        better version of the same episode can still win. That wait used to be
        indistinguishable from a stuck scheduler: same 排队中 label, same
        等待下载槽位 caption, no start time. Name the stage and the moment it
        becomes due so a normal wait never reads as a hang again.
        """
        status = str(item.get("status") or "")
        stage = str(item.get("stage") or "")
        if status == "pending_download" and stage == "compare":
            created = self.parse_task_time(item.get("created_at"))
            wait_until = ""
            if created:
                try:
                    wait_until = (datetime.fromisoformat(created) + timedelta(seconds=self.EPISODE_COMPARE_WINDOW_SECONDS)).isoformat()
                except (TypeError, ValueError, OverflowError):
                    wait_until = ""
            return {"status_label": "待比较", "wait_reason": "同集多版本比较中", "wait_until": wait_until}
        if status == "pending_reconciliation":
            return {"status_label": "提交对账中", "wait_reason": "已提交 Gopeed，等待对账确认", "wait_until": ""}
        if status == "pending_download":
            return {"status_label": "排队中", "wait_reason": "等待下载槽位", "wait_until": ""}
        return {"status_label": self.TASK_CENTER_STATUS_LABELS.get(status, status), "wait_reason": "", "wait_until": ""}

    def task_center_identity(self, item: dict[str, Any]) -> str:
        try:
            tmdb_id = int(item.get("tmdb_id") or 0)
        except (TypeError, ValueError):
            tmdb_id = 0
        try:
            season = int(item.get("season") or item.get("season_number") or 0)
            episode = int(item.get("episode") or item.get("episode_number") or 0)
        except (TypeError, ValueError):
            season, episode = 0, 0
        if tmdb_id and (season or episode):
            return f"tmdb:{tmdb_id}:s{season}:e{episode}"
        filename = str(item.get("planned_name") or item.get("upload_name") or item.get("name") or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
        if filename:
            return "file:" + re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", filename).casefold(), flags=re.UNICODE)
        task_id = str(item.get("task_id") or item.get("id") or item.get("gopeed_task_id") or "").strip()
        return "id:" + task_id if task_id else "fallback:" + re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(item.get("title") or "未命名任务")).casefold(), flags=re.UNICODE)

    def task_center_priority(self, item: dict[str, Any]) -> int:
        # 同一集有进行中任务时，旧失败任务不能遮蔽它；失败只在没有更新进展时展示。
        if self.queue_status(item) == "failed":
            return 1
        if item.get("_source") == "CD2":
            return 4
        if item.get("_source") in {"Gopeed", "视界"}:
            return 3
        return 2

    async def get_cd2_task_center_items(self) -> list[dict[str, Any]]:
        token = await asyncio.to_thread(self.cd2_client.read_token, self.CD2_TOKEN_FILE)
        if not token:
            return []
        try:
            raw_tasks = await self.measured_cd2_uploads(token)
        except (self.grpc.RpcError, OSError, ValueError) as exc:
            logging.warning("task center CD2 poll failed (%s)", type(exc).__name__)
            return []
        items: list[dict[str, Any]] = []
        for raw in raw_tasks:
            if not isinstance(raw, dict):
                continue
            raw_status = str(raw.get("status") or "").casefold()
            if raw_status in {"done", "completed", "success", "finished"}:
                status = "done"
            elif raw_status in {"failed", "error", "fail"}:
                status = "failed"
            elif raw_status in {"pending", "queued", "waiting"}:
                status = "pending_upload"
            else:
                status = "uploading"
            items.append({
                **raw, "id": raw.get("id") or raw.get("task_id") or raw.get("name"),
                "name": raw.get("name") or raw.get("upload_name") or "未命名上传",
                "planned_name": raw.get("name") or raw.get("upload_name") or "未命名上传",
                "title": raw.get("title") or raw.get("series_name") or raw.get("name") or "未命名上传",
                "size": raw.get("size") or raw.get("total_size") or 0,
                "total_size": raw.get("size") or raw.get("total_size") or 0,
                "transferred": raw.get("transferred") or raw.get("uploaded") or 0,
                "downloaded": raw.get("transferred") or raw.get("uploaded") or 0,
                "speed": raw.get("speed") or 0,
                "status": status, "_kind": "upload", "_source": "CD2",
            })
        return items

    async def get_task_center_media_metadata(self, item: dict[str, Any], image_base: str = "https://image.tmdb.org/t/p") -> dict[str, Any]:
        try:
            tmdb_id = int(item.get("tmdb_id") or 0)
        except (TypeError, ValueError):
            tmdb_id = 0
        media_type = str(item.get("media_type") or ("tv" if item.get("season") or item.get("episode") else "movie"))
        if tmdb_id <= 0 or media_type not in {"tv", "movie"}:
            return {}
        matched = await self.canonical_match_for_existing({"tmdb_id": tmdb_id, "media_type": media_type, "poster_url": item.get("poster_url") or ""}, image_base)
        if matched and not matched.get("poster_url"):
            try:
                payload, resolved_image_base = await self.tmdb_request(f"{media_type}/{tmdb_id}", {"language": "zh-CN"})
                poster = self.tmdb_image_url(payload.get("poster_path"), resolved_image_base or image_base)
                if poster:
                    matched = {**matched, "poster_url": poster}
            except (self.HTTPException, TypeError, ValueError):
                pass
        return matched or {}

    def normalize_gopeed_task(self, item: dict[str, Any], known: dict[str, Any] | None = None) -> dict[str, Any]:
        raw_status = str(item.get("status") or "").casefold()
        status = {"running": "downloading", "ready": "pending_download", "wait": "pending_download", "pause": "pause", "error": "failed", "done": "done"}.get(raw_status, raw_status or "pending_download")
        meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
        opts = meta.get("opts") if isinstance(meta.get("opts"), dict) else {}
        res = meta.get("res") if isinstance(meta.get("res"), dict) else {}
        progress, speed = self.gopeed_progress(item)
        name = str(opts.get("name") or item.get("name") or "")
        result = {
            **dict(known or {}), **item,
            "id": str(item.get("id") or item.get("taskId") or ""),
            "gopeed_task_id": str(item.get("id") or item.get("taskId") or ""),
            "name": name or (known or {}).get("name") or "未命名下载",
            "planned_name": name or (known or {}).get("planned_name") or "",
            "size": int(res.get("size") or item.get("size") or (known or {}).get("size") or 0),
            "total_size": int(res.get("size") or item.get("size") or (known or {}).get("size") or 0),
            "downloaded": progress if progress is not None else int((known or {}).get("downloaded") or 0),
            "speed": speed if speed is not None else 0,
            "status": status,
            "error": item.get("errorMessage") or item.get("error") or (known or {}).get("error") or "",
            "_kind": "download", "_source": (known or {}).get("_source") or "Gopeed",
        }
        return result

    async def get_owned_task_center_items(self) -> list[dict[str, Any]]:
        rows = await asyncio.to_thread(self.CHANNEL_DB.list_media_tasks, 2000)
        items: list[dict[str, Any]] = []
        for row in rows:
            item = {key: value for key, value in row.items() if key != "gopeed_req"}
            item.update({
                "id": row.get("task_id"), "task_id": row.get("task_id"),
                "name": row.get("planned_name") or row.get("title"),
                "_kind": "upload" if row.get("stage") in {"upload", "cd2_copy"} or row.get("status") in {"pending_upload", "uploading"} else "download",
                "_source": "视界",
            })
            items.append(item)
        for confirmation in await asyncio.to_thread(self.CHANNEL_DB.list_match_confirmations, 500):
            items.append({
                **confirmation,
                "id": f"match:{confirmation.get('channel_id')}:{confirmation.get('message_id')}",
                "task_id": f"match:{confirmation.get('channel_id')}:{confirmation.get('message_id')}",
                "title": str(confirmation.get("title") or "待确认匹配"),
                "name": str(confirmation.get("title") or "待确认匹配"),
                "planned_name": str(confirmation.get("title") or "待确认匹配"),
                "status": "waiting", "_kind": "download", "_source": "频道匹配",
                "_task_type": "match_confirmation", "candidate_items": confirmation.get("match_candidates") or [],
            })
        return items

    async def get_task_center_items(self) -> list[dict[str, Any]]:
        combined = await self.get_owned_task_center_items()
        if self.GOPEED_TOKEN:
            try:
                gopeed_tasks = list((await self._current_gopeed_tasks()).values())
                by_id = {str(item.get("gopeed_task_id") or ""): item for item in combined if item.get("gopeed_task_id")}
                by_name = {self.normalize_subscription_title(str(item.get("planned_name") or item.get("name") or "")): item for item in combined if item.get("planned_name") or item.get("name")}
                for task in gopeed_tasks:
                    task_id = str(task.get("id") or task.get("taskId") or "")
                    meta = task.get("meta") if isinstance(task.get("meta"), dict) else {}
                    opts = meta.get("opts") if isinstance(meta.get("opts"), dict) else {}
                    name = str(opts.get("name") or task.get("name") or "")
                    known = by_id.get(task_id) or by_name.get(self.normalize_subscription_title(name))
                    combined.append(self.normalize_gopeed_task(task, known))
            except self.HTTPException as exc:
                logging.warning("task center Gopeed query failed (%s)", type(exc).__name__)
        cd2_items = await self.get_cd2_task_center_items()
        # CD2 progress entries identify files by their mounted filename, while the
        # Horizon row carries the TMDB episode identity. Join by normalized planned
        # filename so the live CD2 counters replace the pending Horizon counters.
        owned_by_filename = {
            self.normalize_subscription_title(str(item.get("planned_name") or item.get("name") or "")): item
            for item in combined
            if item.get("_source") == "视界" and (item.get("planned_name") or item.get("name"))
        }
        for item in cd2_items:
            filename_key = self.normalize_subscription_title(str(item.get("planned_name") or item.get("name") or ""))
            known = owned_by_filename.get(filename_key) if filename_key else None
            if known:
                item = {**known, **item}
                # Owned row's downloaded=size is local copy progress; CD2 transferred is real upload progress.
                item["downloaded"] = item.get("transferred") or 0
                item["speed"] = item.get("speed") or 0
                item["_kind"] = "upload"
                item["_source"] = "CD2"
            combined.append(item)
        by_key: dict[str, dict[str, Any]] = {}
        done_keys = {self.task_center_identity(raw) for raw in combined if self.queue_status(raw) == "done"}
        for raw in combined:
            status = self.queue_status(raw)
            if status == "done":
                continue
            # 同一集已经有版本成功入库，旧失败任务不再展示。
            if status == "failed" and self.task_center_identity(raw) in done_keys:
                continue
            group = self.task_center_group(raw)
            if not group:
                continue
            item = {**raw, "status": status, "_task_group": group}
            if group == "upload" and item.get("_source") != "CD2":
                item["downloaded"] = item.get("transferred") or 0
                item["speed"] = 0
            key = self.task_center_identity(item)
            previous = by_key.get(key)
            if not previous or self.task_center_priority(item) > self.task_center_priority(previous):
                by_key[key] = item
        return sorted(by_key.values(), key=lambda item: str(item.get("task_time") or item.get("created_at") or ""), reverse=True)

    def safe_gopeed_local_file(self, task: dict[str, Any], local_row: dict[str, Any] | None = None) -> Path | None:
        local = dict(local_row or {})
        planned = str(local.get("planned_name") or task.get("name") or "").strip()
        local.setdefault("planned_name", planned)
        local.setdefault("title", planned)
        located = self.locate_gopeed_download(task, local)
        if located:
            try:
                located.resolve(strict=True).relative_to(self.DOWNLOADS_DIR.resolve())
                return located
            except (OSError, ValueError):
                return None
        raw = str(local.get("download_path") or "")
        if raw:
            try:
                path = Path(raw).resolve(strict=True)
                path.relative_to(self.DOWNLOADS_DIR.resolve())
                if path.is_file():
                    return path
            except (OSError, ValueError):
                return None
        return None

    def parse_gopeed_snapshot(self, payload: Any) -> dict[str, dict[str, Any]]:
        """Accept complete task lists only. Never silently drop malformed rows."""
        totals = []
        while isinstance(payload, dict):
            if (str(payload.get("code", 0)) != "0" or payload.get("success") is False
                    or payload.get("error") or payload.get("hasMore") or payload.get("has_more")
                    or payload.get("next") or payload.get("nextCursor") or payload.get("partial")
                    or payload.get("complete") is False or payload.get("offset", 0) not in (0, "0")):
                raise ValueError("unsuccessful or incomplete Gopeed listing")
            for field in ("total", "totalCount", "total_count"):
                if field in payload:
                    totals.append(str(payload[field]))
            containers = [payload[key] for key in ("tasks", "data", "list") if key in payload]
            if len(containers) != 1:
                raise ValueError("ambiguous Gopeed listing")
            payload = containers[0]
        if not isinstance(payload, list) or any(total != str(len(payload)) for total in totals):
            raise ValueError("missing or partial Gopeed task list")
        tasks = {}
        for item in payload:
            if not isinstance(item, dict):
                raise ValueError("invalid Gopeed task")
            key = item.get("id") or item.get("taskId")
            if type(key) not in (str, int) or not str(key).strip() or str(key) in tasks:
                raise ValueError("invalid or duplicate Gopeed task ID")
            tasks[str(key)] = item
        return tasks

    async def _current_gopeed_tasks(self, timeout: float = 10) -> dict[str, dict[str, Any]]:
        try:
            with self.DEPENDENCIES["gopeed_tasks"].measure():
                payload = await self.gopeed_request("GET", "/api/v1/tasks", timeout=timeout)
                return self.parse_gopeed_snapshot(payload)
        except (ValueError, TypeError, self.httpx.HTTPError) as exc:
            raise self.HTTPException(status_code=503, detail="Gopeed 任务列表不完整，暂缓对账") from exc

    async def _delete_gopeed_task(self, task_id: str, task: dict[str, Any] | None, local_row: dict[str, Any] | None) -> None:
        if task is not None:
            await self.gopeed_request("DELETE", f"/api/v1/tasks/{urllib.parse.quote(task_id, safe='')}?force=false", timeout=15)
        local_file = self.safe_gopeed_local_file(task or {}, local_row)
        if local_file:
            await asyncio.to_thread(local_file.unlink)
            await asyncio.to_thread(self.remove_empty_legacy_task_dir, local_file)
        if local_row and local_row.get("task_id"):
            await asyncio.to_thread(self.CHANNEL_DB.delete_media_task, str(local_row["task_id"]))

    async def _task_action_gopeed_map(self) -> dict[str, dict[str, Any]]:
        return await self._current_gopeed_tasks()

    async def reconcile_gopeed_submissions(self) -> int:
        pending = await asyncio.to_thread(self.CHANNEL_DB.list_pending_submissions)
        if not pending:
            return 0
        try:
            tasks = list((await self._current_gopeed_tasks()).values())
        except (self.HTTPException, ValueError, TypeError) as exc:
            logging.info("Gopeed task list unavailable, retaining pending submissions (%s)", type(exc).__name__)
            return 0
        reconciled = 0
        for row in pending:
            matches = [task for task in tasks if self.gopeed_reconciliation_matches(task, str(row.get("task_id") or ""), str(row.get("planned_name") or ""))]
            if not matches and self.gopeed_submit_is_stale(row):
                changes = {"status": "failed", "stage": "download",
                           "error": "Gopeed 未找到这次提交，已释放下载槽位，可重试或重新转存"}
            elif len(matches) == 1:
                remote_id = matches[0].get("id") or matches[0].get("taskId")
                changes = {"status": "downloading", "stage": "download",
                           "gopeed_task_id": str(remote_id), "error": ""}
            else:
                continue
            try:
                changed = await asyncio.to_thread(
                    self.CHANNEL_DB.update_media_task, str(row["task_id"]),
                    expected_updated_at=row["updated_at"], **changes,
                )
                if changed:
                    reconciled += 1
            except (OSError, sqlite3.Error) as exc:
                logging.warning("Gopeed 对账写入失败 task=%s error=%s", row.get("task_id"), type(exc).__name__)
        return reconciled

