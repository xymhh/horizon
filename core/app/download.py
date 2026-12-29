"""download（core/app 用例服务，P0.5 从 backend/main.py 下沉，行为零变化）。"""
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


_FETCH_EMBY_MISSING = object()


class DownloadMixin:
    def gopeed_submit_is_stale(self, row: dict[str, Any], now: float | None = None) -> bool:
        """A submit parked this long with no Gopeed task is dead, not in flight."""
        stamp = self.parse_task_time(row.get("updated_at")) or self.parse_task_time(row.get("created_at"))
        if not stamp:
            return False
        try:
            age = (self.time.time() if now is None else now) - datetime.fromisoformat(stamp).timestamp()
        except (TypeError, ValueError, OverflowError):
            return False
        return age >= self.GOPEED_SUBMIT_STALE_SECONDS

    def flatten_gopeed_tasks(self, payload: Any) -> list[dict[str, Any]]:
        if isinstance(payload, list):
            return [x for x in payload if isinstance(x, dict)]
        if isinstance(payload, dict):
            for key in ("tasks", "data", "list"):
                if isinstance(payload.get(key), list):
                    return [x for x in payload[key] if isinstance(x, dict)]
            if isinstance(payload.get("data"), dict):
                return flatten_gopeed_tasks(payload["data"])
        return []

    def horizon_download_path(self) -> str:
        """Gopeed only allows its configured download directory (and category
        dirs) — a horizon subfolder is rejected as "download directory is not
        in white list", which is why manual Gopeed downloads worked while
        Horizon submissions failed. Download into the default directory; the
        unique [horizon-<task_id>] filename tag prevents collisions."""
        return self.GOPEED_DOWNLOAD_PATH

    def gopeed_reconciliation_matches(self, task: dict[str, Any], task_id: str, planned_name: str = "") -> bool:

        meta = task.get("meta") if isinstance(task.get("meta"), dict) else {}
        opts = meta.get("opts") if isinstance(meta.get("opts"), dict) else {}
        path = str(opts.get("path") or "").replace("\\", "/").rstrip("/")
        name = str(opts.get("name") or "")
        # Current layout: Gopeed default directory, identity is the unique tag
        # in the download filename (planned name kept as a fallback). The old
        # shared horizon subfolder is accepted for tasks submitted before the
        # whitelist fix.
        if path in {self.horizon_download_path(), str(Path(self.GOPEED_DOWNLOAD_PATH) / "horizon")}:
            marker = f"[horizon-{re.sub(r'[^A-Za-z0-9_-]', '', str(task_id))}]"
            return marker in name or (bool(planned_name) and name == planned_name)
        # Compatibility for tasks submitted by older Horizon versions, which
        # used one horizon-<task_id> directory per download.
        if path == str(Path(self.GOPEED_DOWNLOAD_PATH) / f"horizon-{task_id}"):
            return True
        expected = f"[horizon-{re.sub(r'[^A-Za-z0-9_-]', '', str(task_id))}]"
        return expected in (name or str(task.get("name") or ""))

    def remove_empty_legacy_task_dir(self, local_path: Path) -> None:
        """Drop a now-empty legacy horizon-<task_id> folder; never the shared
        horizon directory and never a folder that still holds files."""
        parent = local_path.parent
        if parent.name.startswith("horizon-"):
            try:
                parent.rmdir()
            except OSError:
                pass

    def gopeed_progress(self, task: dict[str, Any]) -> tuple[int | None, float | None]:
        progress = task.get("progress") if isinstance(task.get("progress"), dict) else {}
        downloaded = progress.get("downloaded", progress.get("downloadedSize", task.get("downloaded", task.get("downloadedSize"))))
        speed = progress.get("speed", task.get("speed", task.get("downloadSpeed")))
        try:
            downloaded = int(downloaded) if downloaded is not None else None
        except (TypeError, ValueError):
            downloaded = None
        try:
            speed = float(speed) if speed is not None else None
        except (TypeError, ValueError):
            speed = None
        return downloaded, speed

    def _apply_progress(self, item: dict[str, Any], downloaded: int | None, speed: float | None, total: int | None) -> None:
        if total:
            item["total_size"] = total
        if downloaded is not None:
            item["downloaded"] = downloaded
            item["progress_available"] = True
        if speed is not None:
            item["speed"] = speed
        size = int(item.get("total_size") or item.get("size") or 0)
        if downloaded is not None and speed and speed > 0 and size > downloaded:
            item["eta_seconds"] = round((size - downloaded) / speed)

    async def enrich_gopeed_progress(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """给下载中任务补 Gopeed 实时速度/已下载/剩余时间。

        插件队列不存 gopeed_task_id,按任务名(= planned_name/upload_name)匹配;
        有 id 时优先 id。匹配不到就不显示进度,不编造。"""
        candidates = [x for x in items if x.get("status") == "downloading"]
        if not candidates:
            return items
        if self.MOCK_DATA:
            for item in candidates:
                progress = self.MOCK_GOPEED_TASKS.get(str(item.get("gopeed_task_id") or ""))
                if progress:
                    self._apply_progress(item, progress["downloaded"], progress["speed"], int(item.get("size") or 0))
            return items
        if not self.GOPEED_TOKEN:
            return items
        headers = {"X-Api-Token": self.GOPEED_TOKEN}
        try:
            async with self.httpx.AsyncClient(timeout=5) as client:
                response = await client.get(f"{self.GOPEED_BASE_URL}/api/v1/tasks", headers=headers)
                response.raise_for_status()
                tasks = self.flatten_gopeed_tasks(response.json())
        except (self.httpx.HTTPError, ValueError) as exc:
            logging.warning("Gopeed 进度暂不可用: %s", exc)
            return items
        by_id = {str(t.get("id", t.get("taskId", ""))): t for t in tasks}
        by_name: dict[str, dict[str, Any]] = {}
        for task in tasks:
            name = str(task.get("name") or (task.get("meta") or {}).get("opts", {}).get("name") or "")
            if name and task.get("status") in {"running", "pause", "wait"}:
                by_name.setdefault(name, task)
        for item in candidates:
            task = by_id.get(str(item.get("gopeed_task_id") or ""))
            if task is None:
                for key in ("planned_name", "upload_name", "name"):
                    task = by_name.get(str(item.get(key) or ""))
                    if task is not None:
                        break
            if task is None:
                continue
            downloaded, speed = self.gopeed_progress(task)
            if not item.get("task_time"):
                for time_key in ("createdAt", "createTime", "created_at", "updatedAt", "updated_at", "startTime", "startedAt", "start_time"):
                    parsed_time = self.parse_task_time(task.get(time_key))
                    if parsed_time:
                        item["task_time"] = parsed_time
                        break
            res = (task.get("meta") or {}).get("res") or {}
            total = res.get("size") or task.get("size")
            try:
                total = int(total) if total else None
            except (TypeError, ValueError):
                total = None
            self._apply_progress(item, downloaded, speed, total)
        return items

    def _item_key(self, item: dict[str, Any]) -> str:
        return str(item.get("id") or item.get("planned_name") or item.get("name") or "")

    def track_upload_completions(self, items: list[dict[str, Any]]) -> None:
        now = self.time.time()
        for item in items:
            key = self._item_key(item)
            if not key:
                continue
            if item.get("status") in {"pending_upload", "uploading"}:
                self._upload_seen.setdefault(key, now)
            elif item.get("status") == "done" and key in self._upload_seen:
                self._upload_done_events.append((now, int(item.get("size") or 0)))
                del self._upload_seen[key]
        cutoff = now - self.UPLOAD_EST_WINDOW
        self._upload_done_events[:] = [e for e in self._upload_done_events if e[0] >= cutoff]
        for key in [k for k, at in self._upload_seen.items() if at < cutoff]:
            del self._upload_seen[key]

    def upload_speed_estimate(self) -> float:
        if not self._upload_done_events:
            return 0.0
        now = self.time.time()
        span = max(60.0, now - self._upload_done_events[0][0])
        return sum(size for _, size in self._upload_done_events) / span

    async def refresh_cd2_dir(self) -> None:
        if self.MOCK_DATA or self.time.monotonic() - self._cd2_dir_cache["at"] < 120:
            return
        try:
            settings = await self.get_settings_data()
            if settings.get("cd2_upload_dir"):
                self._cd2_dir_cache["dir"] = str(settings["cd2_upload_dir"])
        except Exception as exc:
            logging.warning("读取 cd2_upload_dir 失败,用缓存值: %s", exc)
        self._cd2_dir_cache["at"] = self.time.monotonic()

    def upload_channel_label(self) -> str:
        return f"CD2 复制到 {self._cd2_dir_cache['dir']}"

    async def get_queues_data(self) -> dict[str, list[dict[str, Any]]]:
        combined: list[dict[str, Any]] = list(self.MOCK_QUEUES) if self.MOCK_DATA else []
        queue_file_mtime = 0.0
        owned_rows = await asyncio.to_thread(self.CHANNEL_DB.list_media_tasks, 500)
        for row in owned_rows:
            public_row = {key: value for key, value in row.items() if key != "gopeed_req"}
            combined.append({
                **public_row, "id": row.get("task_id"), "title": row.get("title"), "tmdb_id": row.get("tmdb_id"),
                "media_type": row.get("media_type"), "planned_name": row.get("planned_name"), "name": row.get("planned_name"),
                "size": row.get("size"), "downloaded": row.get("downloaded"), "speed": row.get("speed"),
                "status": row.get("status"), "gopeed_task_id": row.get("gopeed_task_id"), "task_time": row.get("created_at"),
                "_source": "视界", "_kind": "upload" if row.get("status") in {"pending_upload", "uploading"} else "download",
            })
        for confirmation in await asyncio.to_thread(self.CHANNEL_DB.list_match_confirmations, 500):
            combined.append({
                **confirmation,
                "id": f"match:{confirmation.get('channel_id')}:{confirmation.get('message_id')}",
                "task_id": f"match:{confirmation.get('channel_id')}:{confirmation.get('message_id')}",
                "title": str(confirmation.get("title") or "待确认匹配"),
                "name": str(confirmation.get("title") or "待确认匹配"),
                "planned_name": str(confirmation.get("title") or "待确认匹配"),
                "status": "waiting",
                "task_time": confirmation.get("date") or confirmation.get("created_at"),
                "_kind": "download", "_source": "频道匹配", "_task_type": "match_confirmation",
                "candidate_items": confirmation.get("match_candidates") or [],
            })
        items = [self.normalize_queue_item(x) for x in combined]
        for item in items:
            item.setdefault("title", item.get("planned_name") or item.get("name") or "未命名任务")
            item.setdefault("year", 0)
            key = ":".join((str(item.get("gopeed_task_id") or item.get("task_id") or ""), str(item.get("planned_name") or item.get("upload_name") or item.get("name") or ""), str(item.get("tmdb_id") or ""), str(item.get("season") or ""), str(item.get("episode") or "")))
            if not item.get("task_time"):
                item["task_time"] = await asyncio.to_thread(self.CHANNEL_DB.observe_task, key or f"{item.get('title')}:{item.get('size')}")
        items = await self.enrich_gopeed_progress(items)
        fallback_time = datetime.fromtimestamp(queue_file_mtime, timezone.utc).isoformat() if queue_file_mtime else ""
        for item in items:
            if not item.get("task_time"):
                key = ":".join((str(item.get("gopeed_task_id") or item.get("task_id") or ""), str(item.get("planned_name") or item.get("upload_name") or item.get("name") or ""), str(item.get("tmdb_id") or ""), str(item.get("season") or ""), str(item.get("episode") or "")))
                item["task_time"] = fallback_time or await asyncio.to_thread(self.CHANNEL_DB.observe_task, key or f"{item.get('title')}:{item.get('size')}")
        await self.refresh_cd2_dir()
        self.track_upload_completions(items)
        est = self.upload_speed_estimate()
        for item in items:
            if item.get("status") in {"pending_upload", "uploading"}:
                item["upload_channel"] = self.upload_channel_label()
                if est > 0:
                    item["upload_speed_est"] = est
                    if item.get("size"):
                        item["upload_eta_seconds"] = round(int(item["size"]) / est)
        return {"download": items, "upload": [dict(item) for item in items]}

    def gopeed_data(self, payload: Any) -> Any:
        if isinstance(payload, dict) and "code" in payload:
            if int(payload.get("code") or 0) != 0:
                raise self.HTTPException(status_code=502, detail=f"Gopeed API 失败: {str(payload.get('msg') or payload.get('message') or '未知错误')[:300]}")
            return payload.get("data") if "data" in payload else payload
        return payload

    async def gopeed_request(self, method: str, path: str, payload: Any = None, timeout: float = 120) -> Any:
        headers = {"X-Api-Token": self.GOPEED_TOKEN} if self.GOPEED_TOKEN else {}
        try:
            async with self.httpx.AsyncClient(timeout=timeout) as client:
                response = await client.request(method, f"{self.GOPEED_BASE_URL}{path}", headers=headers, json=payload)
            if response.status_code >= 400:
                logging.warning("Gopeed API failed method=%s path=%s status=%s", method, path, response.status_code)
                raise self.HTTPException(status_code=502, detail=f"Gopeed {method} {path} 返回 HTTP {response.status_code}")
            if not response.content:
                return {}
            result = response.json()
            if method == "GET" and path == "/api/v1/tasks":
                if response.status_code != 200 or "content-range" in response.headers:
                    raise self.HTTPException(status_code=503, detail="Gopeed 未返回完整任务列表")
                # Keep the envelope so pagination and error flags can be checked.
                return result
            return self.gopeed_data(result)
        except self.HTTPException:
            raise
        except self.httpx.HTTPError as exc:
            logging.warning("Gopeed API request failed method=%s path=%s error=%s", method, path, type(exc).__name__)
            raise self.HTTPException(status_code=502, detail=f"无法连接 Gopeed（{type(exc).__name__}）") from exc
        except ValueError as exc:
            raise self.HTTPException(status_code=502, detail="Gopeed 返回数据格式无效") from exc

    async def ensure_gopeed_quark_file_limit(self, minimum: int | None = None) -> None:
        if minimum is None:
            minimum = self.GOPEED_QUARK_FILE_LIMIT
        extensions = await self.gopeed_request("GET", "/api/v1/extensions", timeout=15)
        if isinstance(extensions, dict):
            extensions = extensions.get("extensions") or extensions.get("list") or []
        if not isinstance(extensions, list):
            raise self.HTTPException(status_code=502, detail="Gopeed 扩展列表格式无效")
        supported = [
            item for item in extensions
            if isinstance(item, dict) and item.get("identity") in self.GOPEED_QUARK_EXTENSION_IDS
        ]
        if not supported:
            raise self.HTTPException(status_code=503, detail="Gopeed 未安装支持的夸克扩展，无法递归解析分享目录")
        for extension in supported:
            identity = str(extension["identity"])
            extension_settings = extension.get("settings") if isinstance(extension.get("settings"), list) else []
            setting = next((item for item in extension_settings if isinstance(item, dict) and item.get("name") == "max_file_count"), None)
            try:
                current_limit = int(setting.get("value") or 0) if setting else 0
            except (TypeError, ValueError):
                current_limit = 0
            if setting is not None and (current_limit == 0 or current_limit >= minimum):
                continue
            # Only update the file cap. Cookies and other extension settings stay untouched.
            await self.gopeed_request(
                "PUT", f"/api/v1/extensions/{urllib.parse.quote(identity, safe='')}/settings",
                {"settings": {"max_file_count": str(minimum)}}, timeout=15,
            )
            logging.info("Gopeed Quark extension max_file_count raised identity=%s limit=%s", identity, minimum)

    async def resolve_gopeed_quark_share(self, source_url: str) -> tuple[str, list[dict[str, Any]]]:
        try:
            return await self._resolve_gopeed_quark_share_once(source_url)
        except self.HTTPException as exc:
            # The extension holds a per-link lock for 120s; a resolve killed at
            # Gopeed's 60s deadline leaves that lock behind, so an immediate
            # retry just waits on the stale lock and deadlines again. Wait for
            # the lock to expire, then retry once. Callers run this in the
            # background, never inside an HTTP request.
            if "context deadline" not in str(exc.detail):
                raise
            logging.info("Gopeed 解析超时，等扩展同链接锁过期后重试一次")
            await asyncio.sleep(65)
            return await self._resolve_gopeed_quark_share_once(source_url)

    async def _resolve_gopeed_quark_share_once(self, source_url: str) -> tuple[str, list[dict[str, Any]]]:
        await self.ensure_gopeed_quark_file_limit()
        result = await self.gopeed_request("POST", "/api/v1/resolve", {"req": {"url": source_url}}, timeout=300)
        if not isinstance(result, dict):
            raise self.HTTPException(status_code=502, detail="Gopeed 分享解析返回格式无效")
        response_layers = [result]
        nested = result.get("data")
        if isinstance(nested, dict):
            response_layers.append(nested)
            deeper = nested.get("data")
            if isinstance(deeper, dict):
                response_layers.append(deeper)
        resource = next((layer.get("res") or layer.get("resource") for layer in response_layers if isinstance(layer.get("res") or layer.get("resource"), dict)), None)
        files = resource.get("files") if isinstance(resource, dict) else None
        resolved_id = next((str(layer.get("id") or layer.get("rid") or "").strip() for layer in response_layers if layer.get("id") or layer.get("rid")), "")
        if not isinstance(files, list):
            raise self.HTTPException(status_code=502, detail="Gopeed 扩展没有返回完整的分享文件列表")
        files = [item for item in files if isinstance(item, dict)]
        file_count = len(files)
        if file_count < 205 and "094d52802c52" in source_url:
            if resolved_id:
                release_path = f"/api/v1/resolve/{urllib.parse.quote(resolved_id, safe='')}"
                try:
                    await self.gopeed_request("DELETE", release_path, timeout=15)
                except self.HTTPException:
                    pass
            raise self.HTTPException(status_code=502, detail=f"夸克扩展只解析到 {file_count} 个文件，目标分享应有 205 个；未创建下载任务。请检查子目录递归/分页或扩展设置。")
        if file_count == 0:
            raise self.HTTPException(status_code=400, detail="夸克分享中没有可下载文件")
        return resolved_id, files

    async def submit_gopeed_resolved_task(self, resolved_id: str, name: str, download_path: str | None = None) -> str:
        payload = {"rid": resolved_id, "opts": {"name": name, "path": download_path or self.horizon_download_path()}}
        result = await self.gopeed_request("POST", "/api/v1/tasks", payload, timeout=30)
        task_id = self.gopeed_task_id(result)
        if not task_id:
            raise self.HTTPException(status_code=502, detail="Gopeed 没有返回任务 ID")
        return task_id

    async def submit_gopeed_resolved_file(self, req: Any, name: str, download_path: str | None = None) -> str:
        result = await self.gopeed_request("POST", "/api/v1/tasks", {"req": req, "opts": {"name": name, "path": download_path or self.horizon_download_path()}}, timeout=30)
        task_id = self.gopeed_task_id(result)
        if not task_id:
            raise self.HTTPException(status_code=502, detail="Gopeed 没有返回任务 ID")
        return task_id

    async def submit_gopeed_task(self, source_url: str, name: str, download_path: str | None = None) -> str:
        resolved_id, files = await self.resolve_gopeed_quark_share(source_url)
        logging.info("Gopeed Quark share resolved files=%s", len(files))
        if not resolved_id:
            raise self.HTTPException(status_code=502, detail="Gopeed resolve 未返回 ID，无法创建整包任务")
        try:
            return await self.submit_gopeed_resolved_task(resolved_id, name, download_path)
        except Exception:
            try:
                await self.gopeed_request("DELETE", f"/api/v1/resolve/{urllib.parse.quote(resolved_id, safe='')}", timeout=15)
            except self.HTTPException:
                pass
            raise

    async def task_embl_missing_gate(self, tmdb_id: int, media_type: str, season: int, episode: int) -> tuple[bool, str]:
        if media_type != "tv" or episode <= 0 or tmdb_id <= 0:
            return True, ""
        try:
            result = await self.get_emby_missing_data(media_type, tmdb_id)
        except self.HTTPException:
            return True, "Emby 缺集信息暂不可用，未按 Emby 状态阻止任务"
        if not result.get("configured") or not result.get("matched") or result.get("error"):
            return True, "Emby 缺集状态不可用，按任务去重继续"
        missing = {(int(item.get("season") or 0), int(item.get("episode") or 0)) for item in result.get("missing", []) if isinstance(item, dict)}
        if self.episode_already_in_library(season, episode, missing):
            return False, "Emby 已有该集，不重复下载"
        return True, ""

    async def _start_pending_episode_downloads_locked(self) -> int:
        """Submit pending per-episode requests while download and disk limits allow."""
        try:
            settings = await self.get_settings_data()
            limit = max(1, int(settings.get("max_downloads") or self.DEFAULT_SETTINGS["max_downloads"]))
        except Exception:
            limit = int(self.DEFAULT_SETTINGS["max_downloads"])
        rows = await asyncio.to_thread(self.CHANNEL_DB.list_download_scheduler_tasks)
        now = self.time.time()
        for row in rows:
            if row.get("stage") != "compare" or row.get("status") != "pending_download":
                continue
            # The compare window only makes sense for auto transfers, where a
            # better version of the same episode may still arrive from another
            # channel. A manual transfer is an explicit choice: start at once.
            if str(row.get("source") or "") != "auto":
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, str(row["task_id"]), stage="download")
                row["stage"] = "download"
                continue
            created = self.parse_task_time(row.get("created_at"))
            if created:
                try:
                    age = now - datetime.fromisoformat(created).timestamp()
                except (TypeError, ValueError, OverflowError):
                    age = self.EPISODE_COMPARE_WINDOW_SECONDS
                if age >= self.EPISODE_COMPARE_WINDOW_SECONDS:
                    await asyncio.to_thread(self.CHANNEL_DB.update_media_task, str(row["task_id"]), stage="download")
                    row["stage"] = "download"
        # Only reconciliation can release a submission slot. Age alone does not
        # tell us whether the remote accepted the request during an outage.
        active_count = sum(row["status"] in {"downloading", "pending_reconciliation"} for row in rows)
        remaining = max(0, limit - active_count)
        if not remaining:
            return 0
        pending = [row for row in reversed(rows) if row.get("stage") == "download" and row.get("status") == "pending_download" and not row.get("gopeed_task_id")]
        started = 0
        _settings = await self.get_settings_data()
        try:
            reserve = max(0, int(float(_settings.get("disk_reserve_gb") or 20))) * 1024**3
        except (TypeError, ValueError):
            reserve = 20 * 1024**3
        for row in pending:
            if started >= remaining:
                break
            try:
                free = shutil.disk_usage(self.DOWNLOADS_DIR).free
            except OSError:
                logging.warning("无法读取下载盘剩余空间，暂停启动新下载")
                break
            required = max(0, int(row.get("size") or 0))
            if free - required < reserve:
                logging.info("磁盘预留不足，暂停新下载 free=%s required=%s reserve=%s", free, required, reserve)
                break
            task_id = str(row.get("task_id") or "")
            try:
                req = json.loads(str(row.get("gopeed_req") or ""))
                # Persist the submission boundary before Gopeed can create a task.
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="pending_reconciliation", stage="submit", error="Gopeed 提交中")
                started += 1
                gopeed_name = self.gopeed_reconciliation_name(task_id, str(row.get("planned_name") or ""))
                gopeed_id = await self.submit_gopeed_resolved_file(req, gopeed_name, self.horizon_download_path())
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, gopeed_task_id=gopeed_id, status="downloading", stage="download", error="")
            except (json.JSONDecodeError, self.HTTPException, TypeError, OSError, sqlite3.Error) as exc:
                logging.warning("逐集 Gopeed 提交待对账 task=%s error=%s", task_id, type(exc).__name__)
                continue
        return started

    async def start_pending_episode_downloads(self) -> int:
        async with self._EPISODE_START_LOCK:
            return await self._start_pending_episode_downloads_locked()

    async def require_emby_missing(self, tmdb_id: int) -> set[tuple[int, int]] | None:
        """Return missing episodes, or None when Emby has no such series (all missing).

        Fail closed only when Emby is unconfigured or unreachable; a series absent
        from the library is not an error, every episode in the share is missing.
        """
        try:
            emby = await self.get_emby_missing_data("tv", tmdb_id)
        except Exception as exc:
            raise self.HTTPException(status_code=503, detail="Emby 缺集状态不可用，安全起见未创建下载") from exc
        if not emby.get("configured") or emby.get("error"):
            raise self.HTTPException(status_code=503, detail="Emby 缺集状态不可用，安全起见未创建下载")
        if not emby.get("matched"):
            return None
        # Transfer filtering uses transferable_missing (library-absent, regardless
        # of TMDB air date): a share may already carry an episode TMDB still
        # lists as unaired, and it must not be skipped.
        items = emby.get("transferable_missing") or emby.get("missing", [])
        return {
            (int(item.get("season") or 0), int(item.get("episode") or 0))
            for item in items if isinstance(item, dict)
        }

    async def require_emby_present(self, tmdb_id: int) -> set[tuple[int, int]] | None:
        """Episodes actually in Emby, or None when the series is absent.

        TMDB's episode_count lags behind channel shares (a finale pack can
        appear before TMDB adds the episode), so "not in the missing set"
        must not be treated as "already have it" — only presence counts.
        """
        try:
            emby = await self.get_emby_missing_data("tv", tmdb_id)
        except Exception as exc:
            raise self.HTTPException(status_code=503, detail="Emby 缺集状态不可用，安全起见未创建下载") from exc
        if not emby.get("configured") or emby.get("error"):
            raise self.HTTPException(status_code=503, detail="Emby 缺集状态不可用，安全起见未创建下载")
        if not emby.get("matched"):
            return None
        return {
            (int(item.get("season") or 0), int(item.get("episode") or 0))
            for item in emby.get("present", []) if isinstance(item, dict)
        }

    async def enqueue_episode_share(self, 
        *, source_url: str, title: str, tmdb_id: int, year: str, channel_id: str,
        message_id: int | None, source: str, resolved_files: list[dict[str, Any]],
        emby_missing: set[tuple[int, int]] | None | object = _FETCH_EMBY_MISSING,
        season_hint: int = 0,
        emby_present: set[tuple[int, int]] | None = None,
    ) -> dict[str, Any]:
        # emby_present=None means "unknown" (direct callers/tests): fall back to
        # the missing-set filter. create_media_transfer_task passes the real
        # presence set so TMDB-lagging episodes are not skipped.
        if emby_missing is _FETCH_EMBY_MISSING:
            emby_missing = await self.require_emby_missing(tmdb_id)
        rows = await asyncio.to_thread(self.CHANNEL_DB.episode_candidates, {tmdb_id}, source_url, source == "auto")
        active_by_episode = {
            (int(item.get("season") or 1), int(item.get("episode") or 0)): item for item in rows
        }
        # Resolve duplicates inside this share first, then merge against candidates already
        # waiting in the five-minute comparison window for the same tmdb/season/episode.
        largest: dict[tuple[int, int], dict[str, Any]] = {}
        for file in resolved_files:
            # .zip packs are filtered out entirely (Howard 2026-12-29): they
            # pile up gigabytes and fail at naming when the video inside is
            # disguised; a share with only zips creates no tasks.
            if str(file.get("name") or "").lower().endswith(".zip"):
                continue
            season, episode = self.parse_resolved_episode_file(file, season_hint)
            if episode <= 0:
                continue
            key = (season, episode)
            if key not in largest or int(file.get("size") or 0) > int(largest[key].get("size") or 0):
                largest[key] = file
        created: list[dict[str, int]] = []
        skipped: list[dict[str, int]] = []
        for (season, episode), file in sorted(largest.items()):
            if emby_present is not None:
                # Skip only what Emby actually has. An episode TMDB has not
                # counted yet is absent from both sets and must still transfer.
                if (season, episode) in emby_present:
                    skipped.append({"season": season, "episode": episode})
                    continue
            elif emby_missing is not None and (season, episode) not in emby_missing:
                skipped.append({"season": season, "episode": episode})
                continue
            existing = active_by_episode.get((season, episode))
            extension = Path(str(file.get("name") or "")).suffix
            planned_name = self.format_media_filename(title, year, tmdb_id, season, episode, extension)
            if existing:
                if existing.get("stage") == "compare" and int(file.get("size") or 0) > int(existing.get("size") or 0):
                    await asyncio.to_thread(
                        self.CHANNEL_DB.update_media_task, str(existing["task_id"]),
                        gopeed_req=json.dumps(file.get("req"), ensure_ascii=False), size=int(file.get("size") or 0),
                        planned_name=planned_name, error="",
                    )
                    created.append({"season": season, "episode": episode})
                else:
                    skipped.append({"season": season, "episode": episode})
                continue
            row = {
                "task_id": secrets.token_urlsafe(18),
                "dedupe_key": self.task_dedupe_key(tmdb_id, "tv", season, episode, source_url),
                "source": source, "source_url": source_url, "channel_id": channel_id, "message_id": message_id,
                "tmdb_id": tmdb_id, "media_type": "tv", "title": title, "year": year,
                "season": season, "episode": episode, "gopeed_task_id": "",
                "gopeed_req": json.dumps(file.get("req"), ensure_ascii=False), "download_path": "",
                "planned_name": planned_name, "size": int(file.get("size") or 0),
                "downloaded": 0, "speed": 0, "status": "pending_download",
                "stage": "compare" if source == "auto" else "download", "error": "",
            }
            if await asyncio.to_thread(self.CHANNEL_DB.create_media_task, row):
                active_by_episode[(season, episode)] = row
                created.append({"season": season, "episode": episode})
            else:
                skipped.append({"season": season, "episode": episode})
        await self.start_pending_episode_downloads()
        return {"created_count": len(created), "skipped_count": len(skipped), "created_episodes": created, "skipped_episodes": skipped}

    async def transfer_policy_gate(self, *, source: str, title: str, tmdb_id: int, media_type: str) -> tuple[bool, str]:
        """自动转存只认订阅的 TMDB ID，不再按黑白名单关键字匹配（规则在 domain.subscription）。"""
        return self.transfer_allowed(source, tmdb_id, self.subscribed_tmdb_ids())

    async def create_media_transfer_task(self, 
        *, source_url: str, title: str, tmdb_id: int = 0, media_type: str = "", year: str = "",
        season: int = 0, episode: int = 0, channel_id: str = "", message_id: int | None = None,
        source: str = "telegram", share_pw: str = "",
    ) -> dict[str, Any]:
        source_url = str(source_url or "").strip()
        title = str(title or "").strip()
        if not source_url or not title:
            raise self.HTTPException(status_code=400, detail="转存缺少分享链接或 TMDB 标题")
        if not self.is_quark_share_url(source_url):
            raise self.HTTPException(status_code=400, detail="当前视界下载链路仅接入 Gopeed 夸克扩展")
        allowed_by_policy, policy_reason = await self.transfer_policy_gate(source=source, title=title, tmdb_id=int(tmdb_id or 0), media_type=media_type)
        if not allowed_by_policy:
            raise self.HTTPException(status_code=409, detail=policy_reason)
        if source == "auto" and tmdb_id > 0 and tmdb_id not in self.subscribed_tmdb_ids():
            raise self.HTTPException(status_code=409, detail="自动转存 TMDB ID 与视界订阅版本不一致")
        if share_pw and not urllib.parse.parse_qs(urllib.parse.urlparse(source_url).query).get("pwd"):
            parsed = urllib.parse.urlparse(source_url)
            query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
            query.append(("pwd", str(share_pw)))
            source_url = urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(query)))
        if not season and not episode:
            season, episode = self.parse_media_episode(title)
        # Season declared by the caller/title (第二季) must reach episode enqueue;
        # share file names often have no season and would default to season 1.
        season_hint = int(season or 0) or self.parse_title_season(title)
        tmdb_id = int(tmdb_id or 0)
        key = self.task_dedupe_key(tmdb_id, media_type, season, episode, source_url)
        async with self._TASK_CREATE_LOCK:
            existing = await asyncio.to_thread(self.CHANNEL_DB.active_media_task, key)
            if existing and not (media_type == "tv" and tmdb_id > 0):
                return {**existing, "duplicate": True}
            if media_type == "tv" and tmdb_id > 0:
                emby_missing = await self.require_emby_missing(tmdb_id)
                emby_present = await self.require_emby_present(tmdb_id)
                # No all-present shortcut here: TMDB's episode_count can lag a
                # finale pack, so an empty missing set does not prove the share
                # holds nothing new. enqueue filters by actual Emby presence;
                # the auto pre-check keeps duplicate packs from reaching here.
                resolved_id, files = await self.resolve_gopeed_quark_share(source_url)
                try:
                    result = await self.enqueue_episode_share(
                        source_url=source_url, title=title, tmdb_id=tmdb_id, year=year, channel_id=channel_id,
                        message_id=message_id, source=source, resolved_files=files, emby_missing=emby_missing,
                        season_hint=season_hint, emby_present=emby_present,
                    )
                    return {"task_id": "", "source_url": source_url, "title": title, "tmdb_id": tmdb_id,
                            "media_type": "tv", "status": "queued", "duplicate": False, **result}
                except Exception:
                    if resolved_id:
                        try:
                            await self.gopeed_request("DELETE", f"/api/v1/resolve/{urllib.parse.quote(resolved_id, safe='')}", timeout=15)
                        except self.HTTPException:
                            pass
                    raise
            allowed, reason = await self.task_embl_missing_gate(tmdb_id, media_type, season, episode)
            if not allowed:
                raise self.HTTPException(status_code=409, detail=reason)
            plugin_queues = await self.get_queues_data()
            if tmdb_id > 0 and media_type == "tv" and episode > 0:
                for candidate in [*plugin_queues.get("download", []), *plugin_queues.get("upload", [])]:
                    if int(candidate.get("tmdb_id") or 0) == tmdb_id and int(candidate.get("season") or 1) == (season or 1) and int(candidate.get("episode") or 0) == episode and candidate.get("status") not in {"failed", "done"}:
                        raise self.HTTPException(status_code=409, detail="视界队列已有该集任务，避免重复下载")
            task_id = secrets.token_urlsafe(18)
            planned_name = self.format_media_filename(title, year, tmdb_id, season, episode, "mkv")
            task_name = planned_name.rsplit(".", 1)[0]
            row = {
                "task_id": task_id, "dedupe_key": key, "source": source, "source_url": source_url,
                "channel_id": channel_id, "message_id": message_id, "tmdb_id": tmdb_id or None,
                "media_type": media_type, "title": title, "year": year, "season": season, "episode": episode,
                "gopeed_task_id": "", "download_path": "", "planned_name": planned_name,
                "size": 0, "downloaded": 0, "speed": 0, "status": "pending_reconciliation", "stage": "submit", "error": "",
            }
            # A stable local task id is committed before Gopeed can create a remote task.
            # Gopeed has no request_key facility here, so uncertain results remain parked.
            inserted = await asyncio.to_thread(self.CHANNEL_DB.create_media_task, row)
            if not inserted:
                existing = await asyncio.to_thread(self.CHANNEL_DB.active_media_task, key)
                return {**(existing or {}), "duplicate": True}
            try:
                gopeed_id = await self.submit_gopeed_task(source_url, self.gopeed_reconciliation_name(task_id, planned_name), self.horizon_download_path())
            except Exception as exc:
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="pending_reconciliation", stage="submit", error=f"Gopeed 提交结果待对账（{type(exc).__name__}）")
                raise self.HTTPException(status_code=503, detail="Gopeed 提交结果待对账，避免重复创建任务") from exc
            await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, gopeed_task_id=gopeed_id, status="downloading", stage="download", error="")
            return {**row, "gopeed_task_id": gopeed_id, "status": "downloading", "stage": "download", "duplicate": False}

    def locate_gopeed_download(self, task: dict[str, Any], local_task: dict[str, Any]) -> Path | None:
        meta = task.get("meta") if isinstance(task.get("meta"), dict) else {}
        opts = meta.get("opts") if isinstance(meta.get("opts"), dict) else {}
        names = [opts.get("name"), task.get("name"), local_task.get("planned_name"), local_task.get("title")]
        candidates: list[Path] = []
        directories = [self.DOWNLOADS_DIR / "horizon", self.DOWNLOADS_DIR]
        try:
            remote = Path(str(opts.get("path") or self.GOPEED_DOWNLOAD_PATH))
            relative = remote.relative_to(Path(self.GOPEED_DOWNLOAD_PATH))
            mapped = self.DOWNLOADS_DIR / relative
            mapped.resolve().relative_to(self.DOWNLOADS_DIR.resolve())
            directories.insert(0, mapped)
        except (ValueError, OSError):
            pass
        for raw_name in names:
            name = str(raw_name or "").strip()
            if not name:
                continue
            for directory in directories:
                candidates.extend([directory / name, directory / Path(name).name])
                if not Path(name).suffix:
                    candidates.extend(directory.glob(glob.escape(name) + ".*"))
                    candidates.extend(directory.glob(glob.escape(name) + "/**/*"))
        for candidate in candidates:
            try:
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(self.DOWNLOADS_DIR.resolve())
                if resolved.is_file() and resolved.stat().st_size > 0:
                    return resolved
            except (OSError, ValueError):
                continue
        return None

