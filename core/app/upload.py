"""upload（core/app 用例服务，P0.5 从 backend/main.py 下沉，行为零变化）。"""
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


class UploadMixin:
    def unwrap_download_archive(self, path: Path) -> Path:
        """频道分享常把视频打成 zip，ffprobe 认不了会卡命名堆满磁盘。
        解出包内最大视频（保留 horizon 标签名），成功后删 zip。"""
        if path.suffix.lower() != ".zip" or not zipfile.is_zipfile(path):
            return path
        with zipfile.ZipFile(path) as archive:
            members = [i for i in archive.infolist() if not i.is_dir() and Path(i.filename).suffix.lower() in self.VIDEO_SUFFIXES]
            if not members:
                raise RuntimeError("下载的是 zip 包，包内没有视频文件")
            member = max(members, key=lambda i: i.file_size)
            target = path.with_suffix(Path(member.filename).suffix.lower())
            if target.exists():
                raise FileExistsError("解压目标已存在，保留 zip 等待确认")
            tmp = path.with_name(path.name + ".extracting")
            try:
                with archive.open(member) as source, tmp.open("xb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
                if tmp.stat().st_size != member.file_size:
                    raise RuntimeError("zip 解压大小不一致，保留 zip")
                os.replace(tmp, target)
            except BaseException:
                tmp.unlink(missing_ok=True)
                raise
        path.unlink()
        return target

    async def ffprobe_metadata(self, path: Path) -> dict[str, Any]:
        try:
            process = await asyncio.create_subprocess_exec(
                "ffprobe", "-v", "error", "-show_entries", "format=format_name,duration:format_tags=title", "-show_streams", "-of", "json", str(path),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=60)
        except (OSError, asyncio.TimeoutError) as exc:
            raise RuntimeError(f"ffprobe 执行失败（{type(exc).__name__}）") from exc
        if process.returncode != 0:
            raise RuntimeError("ffprobe 无法识别下载文件")
        try:
            metadata = json.loads(stdout.decode("utf-8"))
            if not isinstance(metadata, dict) or not (metadata.get("format") or {}).get("format_name"):
                raise RuntimeError("ffprobe 未返回可识别的媒体容器")
            return metadata
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("ffprobe 返回格式无效") from exc

    def reset_media_task_for_redownload(self, task_id: str) -> None:
        self.CHANNEL_DB.update_media_task(
            task_id, status="pending_download", stage="download", gopeed_task_id="",
            download_path="", downloaded=0, speed=0, error="",
        )

    async def _copy_file_to_shared_cloud(self, local_path: Path, destination: str) -> Path:
        # CloudFS starts async uploads on write. Renaming/deleting a staging file can
        # invalidate that upload, so write the final name once and retain the source.
        target = Path(destination) / local_path.name
        await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
        def copy_once() -> None:
            with local_path.open("rb") as source, target.open("xb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
                output.flush()
                os.fsync(output.fileno())
        await asyncio.to_thread(copy_once)
        return target

    async def _finish_owned_upload(self, task_id: str, local_path: Path, size: int) -> None:
        row = await asyncio.to_thread(self.CHANNEL_DB.get_media_task, task_id)
        gopeed_id = str((row or {}).get("gopeed_task_id") or "")
        if gopeed_id:
            try:
                if gopeed_id in await self._current_gopeed_tasks():
                    await self.gopeed_request("DELETE", f"/api/v1/tasks/{urllib.parse.quote(gopeed_id, safe='')}?force=false", timeout=15)
                    if gopeed_id in await self._current_gopeed_tasks():
                        await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="uploading", stage="cd2_copy", error="远端上传已完成，等待清理 Gopeed 任务")
                        return
            except self.HTTPException as exc:
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="uploading", stage="cd2_copy", error=f"远端上传已完成，清理 Gopeed 任务失败: {exc.detail}")
                return
        preserve_source = bool((row or {}).get("upload_backup_path"))
        try:
            if not preserve_source and local_path.is_file():
                await asyncio.to_thread(local_path.unlink)
                await asyncio.to_thread(self.remove_empty_legacy_task_dir, local_path)
        except OSError as exc:
            await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="uploading", stage="cd2_copy", error=f"115 已完成但本地文件删除失败: {exc}")
            return
        await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="done", stage="done", download_path=str(local_path) if preserve_source else "", downloaded=size, speed=0, error="")

    def pending_uploads_to_start(self, 
        rows: list[dict[str, Any]], upload_limit: int, n115_states: dict[str, str],
    ) -> list[dict[str, Any]]:
        """Limit new CloudFS mount copies by outstanding remote 115 uploads."""
        remote_active = sum(
            1 for row in rows
            if str(row.get("stage") or "") == "cd2_copy"
            and n115_states.get(str(row.get("planned_name") or "")) not in {"done", "failed"}
        )
        available = max(0, max(1, int(upload_limit)) - remote_active)
        pending = [row for row in rows if str(row.get("stage") or "") == "upload"]
        return pending[:available]

    async def _115_list_rows(self, client: self.httpx.AsyncClient, folder_id: str) -> list[dict[str, Any]]:
        response = await client.get(
            "https://webapi.115.com/files",
            params={"aid": 1, "cid": folder_id, "limit": 100, "offset": 0, "count_folders": 1, "show_dir": 1},
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not payload.get("state"):
            raise self.HTTPException(status_code=502, detail="115 文件列表未确认上传状态")
        return [item for item in (payload.get("data") or []) if isinstance(item, dict)]

    async def resolve_115_upload_folder_id(self, env: dict[str, str], client: self.httpx.AsyncClient) -> str:
        """上传目录以 cd2_upload_dir 为准，按路径在 115 里逐级解析目录 ID。

        ENV_115_UPLOAD_PID 是旧的手填 ID，改上传目录后容易忘记同步，
        导致对账查错目录、任务永远卡在上传 0%。配置了
        ENV_115_CLOUDNAS_PID（/CloudNAS 挂载根在 115 的目录 ID）时
        优先按路径解析，手填 ID 只作兜底。
        """
        fallback = str(env.get("ENV_115_UPLOAD_PID") or "").strip()
        root_id = str(env.get("ENV_115_CLOUDNAS_PID") or "").strip()
        if not root_id:
            return fallback
        try:
            upload_dir = str((await self.get_settings_data()).get("cd2_upload_dir") or self.DEFAULT_SETTINGS["cd2_upload_dir"])
        except Exception:
            upload_dir = self.DEFAULT_SETTINGS["cd2_upload_dir"]
        parts = [part for part in Path(upload_dir).parts if part not in {"/", ""}]
        if not parts or parts[0] != "CloudNAS":
            return fallback
        cache_key = f"{root_id}:{upload_dir}"
        if cache_key in self._115_folder_id_cache:
            return self._115_folder_id_cache[cache_key]
        folder_id = root_id
        for segment in parts[1:]:
            match = next(
                (str(item.get("cid") or "") for item in await self._115_list_rows(client, folder_id)
                 if str(item.get("n") or "") == segment and item.get("cid")),
                "",
            )
            if not match:
                logging.warning("115 上传目录 %s 在 115 中找不到 %s，回退手填目录 ID", upload_dir, segment)
                return fallback
            folder_id = match
        self._115_folder_id_cache[cache_key] = folder_id
        return folder_id

    async def get_115_upload_states(self, expected_sizes: dict[str, int] | None = None) -> dict[str, str]:
        """Read the configured 115 upload folder and confirm async CloudFS uploads."""
        with self.DEPENDENCIES["115_uploads"].measure():
            return await self._read_115_upload_states(expected_sizes)

    async def _read_115_upload_states(self, expected_sizes: dict[str, int] | None) -> dict[str, str]:
        env = await self.read_horizon_env()
        cookie = str(env.get("ENV_115_COOKIES") or "").strip()
        if not cookie:
            raise self.HTTPException(status_code=503, detail="视界未配置 115 上传目录或 Cookie，无法确认云端上传完成")
        states: dict[str, str] = {}
        offset = 0
        page_size = 100
        headers = {"Cookie": cookie, "User-Agent": "Mozilla/5.0", "Referer": "https://115.com/"}
        async with self.httpx.AsyncClient(timeout=20, headers=headers) as client:
            folder_id = await self.resolve_115_upload_folder_id(env, client)
            if not folder_id:
                raise self.HTTPException(status_code=503, detail="视界未配置 115 上传目录或 Cookie，无法确认云端上传完成")
            while True:
                response = await client.get(
                    "https://webapi.115.com/files",
                    params={"aid": 1, "cid": folder_id, "limit": page_size, "offset": offset, "count_folders": 1, "show_dir": 1},
                )
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict) or not payload.get("state"):
                    raise self.HTTPException(status_code=502, detail="115 文件列表未确认上传状态")
                rows = payload.get("data") if isinstance(payload.get("data"), list) else []
                for item in rows:
                    if isinstance(item, dict):
                        name, status = self.normalize_115_upload_state(item)
                        if name:
                            if status == "done" and expected_sizes is not None and name in expected_sizes:
                                try:
                                    size = int(item.get("s", item.get("size", -1)))
                                except (TypeError, ValueError):
                                    size = -1
                                if expected_sizes[name] <= 0 or size != expected_sizes[name]:
                                    status = "size_mismatch"
                            # An uploading shadow alongside a clean name still occupies a slot.
                            priorities = {"done": 0, "size_mismatch": 1, "failed": 2, "uploading": 3}
                            if priorities.get(status, 1) >= priorities.get(states.get(name, "done"), 0):
                                states[name] = status
                if len(rows) < page_size:
                    break
                offset += len(rows)
        return states

    async def copy_media_task_to_cd2(self, task_id: str, local_path: Path) -> None:
        destination = str((await self.get_settings_data()).get("cd2_upload_dir") or self.DEFAULT_SETTINGS["cd2_upload_dir"])
        await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="uploading", stage="cd2_copy", error="挂载写入已开始，等待对账", download_path=str(local_path))
        try:
            size = int(local_path.stat().st_size)
            await self._copy_file_to_shared_cloud(local_path, destination)
        except OSError as exc:
            await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="pending_upload", stage="cd2_copy", error=f"挂载写入结果待对账（{type(exc).__name__}），保留本地文件，禁止自动覆盖")
            return
        await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="uploading", stage="cd2_copy", error="等待 115 云端上传完成", download_path=str(local_path), size=size, downloaded=size, speed=0)

    async def _owned_download_step(self, row: dict[str, Any], task: dict[str, Any] | None, semaphore: asyncio.Semaphore) -> dict[str, Any] | None:
        if not task:
            # Gopeed任务消失超过10分钟判失败可重试，不再占槽僵尸。
            updated = self.parse_task_time(row.get("updated_at"))
            age = 0.0
            if updated:
                try: age = self.time.time() - datetime.fromisoformat(updated).timestamp()
                except (TypeError, ValueError, OverflowError): age = 0.0
            if age >= 600:
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, str(row["task_id"]), expected_updated_at=row.get("updated_at"), status="failed", stage="download", speed=0, error="Gopeed 任务已消失，点重试重新下载")
            return None
        async with semaphore:
            status = str(task.get("status") or "").casefold()
            progress, speed_value = self.gopeed_progress(task)
            size_value = int(((task.get("meta") or {}).get("res") or {}).get("size") or task.get("size") or row.get("size") or 0)
            update = {"downloaded": progress or 0, "speed": speed_value or 0, "size": size_value}
            if status in {"error", "failed", "fail"}:
                update.update(status="failed", stage="download", error=str(task.get("error") or task.get("errorMessage") or "Gopeed 下载失败")[:500])
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, str(row["task_id"]), **update)
                return None
            if status in {"pause", "paused"}:
                update.update(status="paused", stage="download", speed=0)
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, str(row["task_id"]), **update)
                return None
            if status not in {"done", "complete", "completed", "success", "finish"}:
                update.update(status="downloading", stage="download")
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, str(row["task_id"]), **update)
                return None
            path = self.locate_gopeed_download(task, row)
            if not path:
                update.update(status="failed", stage="download", error="Gopeed 已完成但在 /app/Downloads 找不到文件")
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, str(row["task_id"]), **update)
                return None
            try:
                path = await asyncio.to_thread(self.unwrap_download_archive, path)
                metadata = await self.ffprobe_metadata(path)
                extension = self.media_extension(metadata, path.suffix)
                final_name = self.format_media_filename(row.get("title") or "", row.get("year"), row.get("tmdb_id"), int(row.get("season") or 0), int(row.get("episode") or 0), extension, metadata)
                target = path.with_name(final_name)
                if target != path:
                    if target.exists():
                        raise FileExistsError("规范文件名已存在，保留源文件等待确认")
                    await asyncio.to_thread(os.replace, path, target)
                update.update(status="pending_upload", stage="upload", download_path=str(target), planned_name=final_name, media_metadata=json.dumps(metadata, ensure_ascii=False), size=target.stat().st_size, downloaded=target.stat().st_size, speed=0, error="")
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, str(row["task_id"]), **update)
                return {**row, **update}
            except (RuntimeError, OSError) as exc:
                update.update(status="failed", stage="naming", error=str(exc)[:500])
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, str(row["task_id"]), **update)
                return None

    async def recover_owned_upload(self, row: dict[str, Any], cd2_available: bool, cd2_by_name: dict[str, dict[str, Any]], states: dict[str, str] | None) -> None:
        """Preserve an orphaned mount target before an explicitly requested retry."""
        task_id = str(row["task_id"])
        name = str(row.get("planned_name") or "")
        if not cd2_available or states is None:
            return
        remote = cd2_by_name.get(name)
        if remote and remote.get("status") not in {"failed", "done"}:
            await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, error="CD2 仍有活动上传，恢复请求保留待处理")
            return
        source = Path(str(row.get("download_path") or ""))
        try:
            source.resolve().relative_to(self.DOWNLOADS_DIR.resolve())
            if not source.is_file():
                raise FileNotFoundError("本地源文件不存在")
            if states.get(name) == "done":
                await self._finish_owned_upload(task_id, source, int(row.get("size") or 0))
                return
            destination = Path(str((await self.get_settings_data()).get("cd2_upload_dir") or self.DEFAULT_SETTINGS["cd2_upload_dir"]))
            target = destination / name
            target.resolve().relative_to(destination.resolve())
            backup = Path(str(row.get("upload_backup_path") or destination / ".horizon-recovery" / task_id / name))
            backup.resolve().relative_to(destination.resolve())
            # Save the backup location before a rename can succeed with its response lost.
            if not row.get("upload_backup_path"):
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, upload_backup_path=str(backup), error="已确认 CD2 无活动上传，保留旧目标后恢复")
            if target.exists():
                if backup.exists():
                    await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, error="旧目标与恢复备份同时存在，保留两者等待确认")
                    return
                await asyncio.to_thread(backup.parent.mkdir, parents=True, exist_ok=True)
                await asyncio.to_thread(os.rename, target, backup)
                # Wait for a fresh 115 listing to confirm the original name is free.
                return
            if states.get(name) == "uploading":
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, error="旧目标已保留，等待 115 原文件名释放后由后台重试")
                return
            await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="pending_upload", stage="upload", error="旧目标已保留，等待后台上传槽位")
        except (OSError, ValueError) as exc:
            await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, error=f"恢复待对账（{type(exc).__name__}），本地源文件及旧目标保留")

    async def _owned_upload_step(self, 
        row: dict[str, Any], semaphore: asyncio.Semaphore,
        cd2_by_name: dict[str, dict[str, Any]], n115_by_name: dict[str, str] | None = None,
        cd2_available: bool = False,
    ) -> None:
        async with semaphore:
            task_id = str(row["task_id"])
            stage = str(row.get("stage") or "")
            path = Path(row.get("download_path") or "")
            if stage == "upload_recovery":
                await self.recover_owned_upload(row, cd2_available, cd2_by_name, n115_by_name)
                return
            if stage == "upload":
                if path.is_file():
                    # Older completed downloads did not persist ffprobe output.
                    # A still-tagged download name must also be renamed here so
                    # the [horizon-...] tag never reaches the upload.
                    if not row.get("media_metadata") or "[horizon-" in path.name:
                        try:
                            path = await asyncio.to_thread(self.unwrap_download_archive, path)
                            metadata = await self.ffprobe_metadata(path)
                            final_name = self.format_media_filename(row.get("title") or "", row.get("year"), row.get("tmdb_id"), int(row.get("season") or 0), int(row.get("episode") or 0), self.media_extension(metadata, path.suffix), metadata)
                            target = path.with_name(final_name)
                            if target != path:
                                if target.exists():
                                    raise FileExistsError("规范文件名已存在，保留源文件等待确认")
                                await asyncio.to_thread(os.replace, path, target)
                            path = target
                            await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, planned_name=final_name, download_path=str(path), media_metadata=json.dumps(metadata, ensure_ascii=False))
                        except (RuntimeError, OSError) as exc:
                            await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="failed", stage="naming", error=str(exc)[:500])
                            return
                    await self.copy_media_task_to_cd2(task_id, path)
                else:
                    await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="failed", stage="upload", speed=0, error="本地源文件不存在，无法上传，点重试重新下载")
                return
            name = str(row.get("planned_name") or "")
            cd2_row = cd2_by_name.get(name)
            n115_status = (n115_by_name or {}).get(name)
            if cd2_row and cd2_row.get("status") == "failed":
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="failed", stage="cd2_copy", error=str(cd2_row.get("error") or "CD2 上传失败")[:500])
            elif n115_status == "done":
                await self._finish_owned_upload(task_id, path, int(row.get("size") or 0))
            elif n115_status is None and n115_by_name is not None and cd2_available and (not cd2_row or cd2_row.get("status") == "done"):
                # The file is gone from the 115 upload folder and CD2 has no
                # task for it: it has usually been organised into the library
                # under a new name, so the planned name will never reappear.
                # Emby presence is the truth; without it, requeue the upload
                # instead of waiting forever and holding an upload slot.
                updated = self.parse_task_time(row.get("updated_at"))
                age = 0.0
                if updated:
                    try:
                        age = self.time.time() - datetime.fromisoformat(updated).timestamp()
                    except (TypeError, ValueError, OverflowError):
                        age = 0.0
                # 复制撞上已存在目标（pending_upload+cd2_copy）多半是同集重复任务：
                # 立刻对账，不等 10 分钟；Emby 已有就收尾，缺集且目标已消失就重传。
                copy_blocked = str(row.get("status") or "") == "pending_upload"
                if (copy_blocked or age >= 600) and int(row.get("episode") or 0) > 0 and int(row.get("tmdb_id") or 0) > 0:
                    emby = await self.get_emby_missing_data("tv", int(row["tmdb_id"]))
                    if emby.get("configured") and not emby.get("error"):
                        missing = {
                            (int(item.get("season") or 0), int(item.get("episode") or 0))
                            for item in (emby.get("transferable_missing") or emby.get("missing", []))
                            if isinstance(item, dict)
                        }
                        if emby.get("matched") and (int(row.get("season") or 1), int(row["episode"])) not in missing:
                            await self._finish_owned_upload(task_id, path, int(row.get("size") or 0))
                        elif (copy_blocked or age >= 3600) and path.is_file():
                            await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="pending_upload", stage="upload", error="115 上传目录无此文件且 Emby 未入库，等待重新上传")
            elif n115_status in {"failed", "size_mismatch"}:
                # 进恢复流程：保留旧目标后重抄，不再停在cd2_copy死等。
                await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="pending_upload", stage="upload_recovery", error="115 上传失败或大小不一致，保留旧目标后自动重传")
            elif n115_status == "uploading":
                if row.get("status") != "uploading" or row.get("error") != "等待 115 云端上传完成":
                    await asyncio.to_thread(self.CHANNEL_DB.update_media_task, task_id, status="uploading", stage="cd2_copy", error="等待 115 云端上传完成")

    async def measured_cd2_uploads(self, token: str) -> list[dict[str, Any]]:
        with self.DEPENDENCIES["cd2_uploads"].measure():
            return await asyncio.to_thread(self.cd2_client.get_upload_tasks, token)

    async def sync_media_transfer_tasks(self) -> None:
        if self.MOCK_DATA:
            return
        await self.reconcile_pending_submissions()
        local_tasks = await asyncio.to_thread(self.CHANNEL_DB.list_active_media_tasks)
        active = [task for task in local_tasks if task.get("status") not in {"done", "failed"}]
        if not active:
            return
        try:
            settings = await self.get_settings_data()
        except Exception:
            settings = self.DEFAULT_SETTINGS
        try:
            download_limit = max(1, int(settings.get("max_downloads") or self.DEFAULT_SETTINGS["max_downloads"]))
            upload_limit = max(1, int(settings.get("max_uploads") or self.DEFAULT_SETTINGS["max_uploads"]))
        except (TypeError, ValueError):
            download_limit, upload_limit = 5, 2
        await self.start_pending_episode_downloads()
        local_tasks = await asyncio.to_thread(self.CHANNEL_DB.list_active_media_tasks)
        active = [task for task in local_tasks if task.get("status") not in {"done", "failed"}]
        download_rows = [row for row in active if str(row.get("stage") or "download") == "download" and row.get("gopeed_task_id")]
        upload_rows = [row for row in active if str(row.get("stage") or "") in {"upload", "cd2_copy", "upload_recovery"}]
        if download_rows:
            try:
                by_id = await self._current_gopeed_tasks(timeout=8)
            except self.HTTPException as exc:
                # Keep all download states intact, but let independent uploads proceed.
                logging.warning("Gopeed queue unavailable (HTTP %s)", exc.status_code)
            else:
                download_semaphore = asyncio.Semaphore(download_limit)
                completed = await asyncio.gather(*(
                    self._owned_download_step(row, by_id.get(str(row.get("gopeed_task_id") or "")), download_semaphore)
                    for row in download_rows
                ), return_exceptions=True)
                for result in completed:
                    if isinstance(result, dict) and result.get("stage") == "upload":
                        upload_rows.append(result)
                    elif isinstance(result, Exception):
                        logging.warning("owned download pipeline step failed (%s)", type(result).__name__)
        if not upload_rows:
            return
        cd2_by_name: dict[str, dict[str, Any]] = {}
        cd2_available = False
        cd2_token = await asyncio.to_thread(self.cd2_client.read_token, self.CD2_TOKEN_FILE)
        if cd2_token:
            try:
                cd2_rows = await self.measured_cd2_uploads(cd2_token)
                for row in cd2_rows:
                    name = str(row.get("name") or "")
                    if name in cd2_by_name:
                        cd2_by_name[name] = {"status": "uploading", "error": "CD2 同名上传不唯一"}
                    else:
                        cd2_by_name[name] = row
                cd2_available = True
            except (self.grpc.RpcError, OSError, ValueError) as exc:
                logging.warning("owned CD2 queue poll failed (%s)", type(exc).__name__)
        n115_by_name: dict[str, str] | None = None
        if any(str(row.get("stage") or "") in {"cd2_copy", "upload_recovery"} for row in upload_rows):
            try:
                n115_by_name = await self.get_115_upload_states({str(row.get("planned_name") or ""): int(row.get("size") or 0) for row in upload_rows})
            except (self.HTTPException, self.httpx.HTTPError, ValueError) as exc:
                logging.warning("115 upload completion check unavailable (%s)", type(exc).__name__)
        rows_to_process = [row for row in upload_rows if str(row.get("stage") or "") in {"cd2_copy", "upload_recovery"}]
        rows_to_process.extend(self.pending_uploads_to_start(upload_rows, upload_limit, n115_by_name or {}))
        upload_semaphore = asyncio.Semaphore(upload_limit)
        results = await asyncio.gather(*(self._owned_upload_step(row, upload_semaphore, cd2_by_name, n115_by_name, cd2_available) for row in rows_to_process), return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                logging.warning("owned upload pipeline step failed (%s)", type(result).__name__)

    def _row_is_fresh(self, row: dict[str, Any]) -> bool:
        try:
            from datetime import datetime, timezone, timedelta
            dt = datetime.fromisoformat(str(row.get("date") or "").replace("Z", "+00:00"))
            return datetime.now(timezone.utc) - dt < timedelta(minutes=10)
        except Exception:
            return False

    async def auto_transfer_channel_rows(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Submit newly matched subscribed messages to the owned task chain."""
        if not rows:
            return []
        current = await self.get_settings_data()
        _, subscriptions = await self.load_canonical_subscriptions(current)
        subscribed_ids = {int(entry.get("tmdb_id") or 0) for entry in subscriptions if int(entry.get("tmdb_id") or 0) > 0}
        submitted: list[dict[str, Any]] = []
        # 按剧预检：缺集已齐、或缺集已被活跃/刚完成任务覆盖的，整批标记不解析分享。
        # 否则积压的几百条重复消息每条解析几十秒，一轮跑不完，新集一直等。
        covered_tmdb: dict[int, tuple[int, int]] = {}
        uncovered_by_tmdb: dict[int, set[tuple[int, int]]] = {}
        tv_ids = {int(r.get("tmdb_id") or 0) for r in rows if str(r.get("media_type") or "") == "tv"} & subscribed_ids
        if tv_ids:
            covered_episodes: dict[int, set[tuple[int, int]]] = {}
            for item in await asyncio.to_thread(self.CHANNEL_DB.episode_candidates, tv_ids):
                covered_episodes.setdefault(item["tmdb_id"], set()).add(
                    (int(item.get("season") or 1), int(item.get("episode") or 0))
                )
            for tid in tv_ids:
                try:
                    # 用已播缺集判断：transferable 含未播未来集，永远不齐，
                    # 拿它做覆盖判断整批都盖不住。
                    emby = await self.get_emby_missing_data("tv", tid)
                except Exception:
                    continue
                if not emby.get("configured") or emby.get("error"):
                    continue
                missing = {(int(i.get("season") or 0), int(i.get("episode") or 0)) for i in emby.get("missing", []) if isinstance(i, dict)}
                aired_max = max(missing | {(int(i.get("season") or 0), int(i.get("episode") or 0)) for i in emby.get("present", []) if isinstance(i, dict)}, default=(0, 0))
                if not missing:
                    covered_tmdb[tid] = aired_max
                    continue
                active_eps = covered_episodes.get(tid, set())
                uncovered_by_tmdb[tid] = missing - active_eps
                if missing <= active_eps:
                    covered_tmdb[tid] = aired_max
        attempts: dict[int, int] = {}
        submitted_tmdb: set[int] = set()
        for row in rows:
            try:
                tmdb_id = int(row.get("tmdb_id") or 0)
            except (TypeError, ValueError):
                tmdb_id = 0
            if tmdb_id <= 0 or tmdb_id not in subscribed_ids:
                continue
            _s, _e = self.parse_title_episode_max(str(row.get("title") or ""))
            _covered = tmdb_id in covered_tmdb and not (_e and (_s or 1, _e) > covered_tmdb[tmdb_id])
            if _covered or (tmdb_id in submitted_tmdb and (attempts.get(tmdb_id, 0) >= 3 or not uncovered_by_tmdb.get(tmdb_id))):
                await asyncio.to_thread(self.CHANNEL_DB.mark_auto_processed, str(row.get("channel_id") or ""), int(row.get("message_id") or 0))
                continue
            attempts[tmdb_id] = attempts.get(tmdb_id, 0) + 1
            season, episode = self.parse_media_episode(str(row.get("title") or ""))
            # matched_title strips 第二季 etc.; keep the raw title's season.
            season = season or self.parse_title_season(str(row.get("title") or ""))
            media_type = str(row.get("media_type") or "")
            if media_type != "tv":
                allowed, reason = await self.task_embl_missing_gate(tmdb_id, media_type, season, episode)
                if not allowed:
                    logging.info("自动转存跳过 title=%s channel=%s channel_id=%s tmdb_id=%s message_id=%s reason=%s", row.get("matched_title") or row.get("title") or "", self.CHANNEL_DB.channel_label(row.get("channel_id")), row.get("channel_id"), tmdb_id, row.get("message_id"), reason)
                    continue
            try:
                task = await self.create_media_transfer_task(
                    source_url=str(row.get("link") or ""), title=str(row.get("matched_title") or row.get("title") or ""),
                    tmdb_id=tmdb_id, media_type=str(row.get("media_type") or ""), year=str(row.get("matched_year") or ""),
                    season=season, episode=episode, channel_id=str(row.get("channel_id") or ""),
                    message_id=int(row.get("message_id") or 0) or None, source="auto",
                )
                submitted.append(task)
                if int(task.get("created_count") or 0) > 0:
                    submitted_tmdb.add(tmdb_id)
                    for _ep in task.get("created_episodes") or []:
                        uncovered_by_tmdb.get(tmdb_id, set()).discard((int(_ep.get("season") or 1), int(_ep.get("episode") or 0)))
                # 建了任务或判定集已齐/重复：标记已处理，不再每轮重扫重解析。
                # Emby 不可用(503)/解析失败走异常分支不标记，下轮重试。
                await asyncio.to_thread(self.CHANNEL_DB.mark_auto_processed, str(row.get("channel_id") or ""), int(row.get("message_id") or 0))
            except self.HTTPException as exc:
                logging.info("自动转存跳过 title=%s channel=%s channel_id=%s message_id=%s reason=%s", row.get("matched_title") or row.get("title") or "", self.CHANNEL_DB.channel_label(row.get("channel_id")), row.get("channel_id"), row.get("message_id"), exc.detail)
            except Exception as exc:
                logging.warning("自动转存处理失败 title=%s channel=%s channel_id=%s message_id=%s error=%s", row.get("matched_title") or row.get("title") or "", self.CHANNEL_DB.channel_label(row.get("channel_id")), row.get("channel_id"), row.get("message_id"), type(exc).__name__)
        return submitted

    async def _channel_auto_transfer_cycle(self) -> None:
        state = await asyncio.to_thread(self.read_phase1_state)
        settings = await self.get_settings_data()
        channel_ids = self.parse_channel_list(settings.get("monitor_channels"))
        if channel_ids and settings.get("enable_channel_monitor", True):
            await self.sync_channel_database(channel_ids)
            # Retry older unmatched rows too, not only the newest 50 the
            # sync just re-checked (throttled inside).
            self.ensure_unmatched_tmdb_backfill()
            if self.auto_transfer_enabled(state):
                # 未处理扫描而非游标差集：重启/暂停/失败漏掉的近7天订阅消息下轮补转，
                # Emby缺集门和任务去重保证不重复下载。
                _, subscriptions = await self.load_canonical_subscriptions(settings)
                subscribed_ids = [int(e.get("tmdb_id") or 0) for e in subscriptions if int(e.get("tmdb_id") or 0) > 0]
                rows = await asyncio.to_thread(self.CHANNEL_DB.list_recent_subscribed_unprocessed, subscribed_ids, 7, 200)
                await self.auto_transfer_channel_rows(rows)

    async def channel_auto_transfer_worker(self) -> None:
        while True:
            try:
                with self.WORKERS["channels"].measure():
                    await self._channel_auto_transfer_cycle()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logging.exception("频道自动转存循环失败 (%s)", type(exc).__name__)
            await asyncio.sleep(300)

    async def media_task_worker(self) -> None:
        while True:
            try:
                with self.WORKERS["media"].measure():
                    await self.sync_media_transfer_tasks()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logging.exception("视界任务同步失败 (%s)", type(exc).__name__)
            await asyncio.sleep(5)

    async def download_scheduler_cycle(self) -> int:
        """Release due downloads independently of upload progress sync.

        sync_media_transfer_tasks() gathers upload steps that copy whole files
        into the CloudNAS mount; that copy can legitimately take minutes. When
        download release lived only inside that loop, a long copy also froze
        the five-minute compare pool and every queued download behind it, with
        no error anywhere. This cycle only reconciles Gopeed submissions and
        starts due downloads, so its longest step is a timed Gopeed request.
        _EPISODE_START_LOCK keeps it from racing the sync loop's own call.
        """
        await self.reconcile_pending_submissions()
        return await self.start_pending_episode_downloads()

    async def download_scheduler_worker(self) -> None:
        while True:
            try:
                with self.WORKERS["download_scheduler"].measure():
                    await self.download_scheduler_cycle()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logging.exception("视界下载调度失败 (%s)", type(exc).__name__)
            await asyncio.sleep(5)

    async def start_media_task_worker(self) -> None:
        if self._TTD_SYNC_WORKER is None or self._TTD_SYNC_WORKER.done():
            self._TTD_SYNC_WORKER = asyncio.create_task(self.ttd_sync_worker())
        self.wake_ai_queue()
        interrupted = await asyncio.to_thread(self.CHANNEL_DB.get_identification_job)
        if interrupted and not str(interrupted.get('job_id')).startswith('single-') and (
                interrupted.get('status') == 'running' or interrupted.get('stage') == 'interrupted'):
            self._unmatched_tmdb_task = asyncio.create_task(self.backfill_unmatched_channel_messages(bool(interrupted.get('retry_failed'))))
        startup_session = self.CONFIG_DIR / "tg_session.session"
        if startup_session.exists():
            try:
                await self.copy_tg_session_to_writable(startup_session, "startup")
                logging.info("已将视界 Telegram session 复制到可写 secrets 目录")
            except OSError as exc:
                logging.warning("复制视界 Telegram session 失败: %s", type(exc).__name__)
        if self._TASK_WORKER is None or self._TASK_WORKER.done():
            self._TASK_WORKER = asyncio.create_task(self.media_task_worker())
        if self._DOWNLOAD_SCHEDULER_WORKER is None or self._DOWNLOAD_SCHEDULER_WORKER.done():
            self._DOWNLOAD_SCHEDULER_WORKER = asyncio.create_task(self.download_scheduler_worker())
        if self._CHANNEL_AUTO_WORKER is None or self._CHANNEL_AUTO_WORKER.done():
            self._CHANNEL_AUTO_WORKER = asyncio.create_task(self.channel_auto_transfer_worker())

