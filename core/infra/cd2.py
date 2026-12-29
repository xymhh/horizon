from __future__ import annotations

import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import grpc
from .cd2_proto import clouddrive_pb2, clouddrive_pb2_grpc

# 由适配器注入（独立版读 CD2_GRPC_TARGET 环境变量）；核心库不直读环境变量。
CD2_GRPC_TARGET = "clouddrive2:19798"


def read_token(path: Path) -> str:
    try:
        token = path.read_text(encoding="utf-8").strip()
        if token:
            os.chmod(path, 0o600)
        return token
    except FileNotFoundError:
        return ""


def store_token(path: Path, token: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".cd2-token-", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(token)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def clear_token(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def _task_name(task: Any) -> str:
    candidate = str(task.key or task.destPath or "").replace("\\", "/").rstrip("/")
    return candidate.rsplit("/", 1)[-1] or "未命名文件"


def _task_status(task: Any) -> str:
    status = str(task.status or "").casefold()
    enum_name = clouddrive_pb2.UploadFileInfo.Status.Name(task.statusEnum)
    if enum_name in {"Error", "FatalError"} or "error" in status:
        return "failed"
    if enum_name == "Finish" or status in {"finish", "finished", "done"}:
        return "done"
    if enum_name == "Transfer" or status in {"transfer", "uploading"}:
        return "uploading"
    if enum_name in {"Cancelled", "Skipped", "Ignored"}:
        return "failed"
    return "pending_upload"


def _task_dict(task: Any) -> dict[str, Any]:
    return {
        "id": str(task.key or task.destPath or _task_name(task)),
        "name": _task_name(task),
        "size": int(task.size),
        "transferred": int(task.transferedBytes),
        "status": _task_status(task),
        "error": str(task.errorMessage or ""),
        "source": "CD2",
    }


# CD2 only reports a global bytes/second plus each task's transferredBytes;
# there is no per-task speed field. Derive per-task speed from the change in
# transferredBytes between polls (smoothed, since CD2 advances in chunks),
# and keep the global figure for the summary so it matches CD2 itself.
_speed_lock = threading.Lock()
_speed_samples: dict[str, tuple[float, int, float]] = {}
_last_global_speed = 0.0


def last_global_speed() -> float:
    with _speed_lock:
        return _last_global_speed


def _apply_upload_speeds(tasks: list[dict[str, Any]], global_speed: float, now: float | None = None) -> list[dict[str, Any]]:
    global _last_global_speed
    stamp = time.monotonic() if now is None else now
    uploading = [task for task in tasks if task.get("status") == "uploading"]
    with _speed_lock:
        _last_global_speed = max(0.0, float(global_speed or 0))
        seen: set[str] = set()
        for task in tasks:
            task_id = str(task.get("id") or "")
            seen.add(task_id)
            if task.get("status") != "uploading":
                task["speed"] = 0.0
                _speed_samples.pop(task_id, None)
                continue
            transferred = int(task.get("transferred") or 0)
            previous = _speed_samples.get(task_id)
            if previous is None:
                # First sighting: seed with an equal share of CD2's global
                # speed; the next poll replaces it with a measured delta.
                speed = _last_global_speed / len(uploading) if uploading else 0.0
                _speed_samples[task_id] = (stamp, transferred, speed)
            else:
                prev_at, prev_bytes, prev_speed = previous
                elapsed = stamp - prev_at
                if elapsed < 1.0:
                    speed = prev_speed
                elif transferred < prev_bytes:
                    speed = 0.0
                    _speed_samples[task_id] = (stamp, transferred, speed)
                else:
                    instant = (transferred - prev_bytes) / elapsed
                    speed = instant if prev_speed <= 0 else 0.5 * prev_speed + 0.5 * instant
                    _speed_samples[task_id] = (stamp, transferred, speed)
            task["speed"] = speed
        for task_id in [key for key, (at, _, _) in _speed_samples.items() if key not in seen and stamp - at > 300]:
            del _speed_samples[task_id]
    return tasks


def get_upload_tasks(token: str) -> list[dict[str, Any]]:
    """Read all upload tasks using CD2's documented Bearer metadata auth."""
    channel = grpc.insecure_channel(CD2_GRPC_TARGET)
    try:
        stub = clouddrive_pb2_grpc.CloudDriveFileSrvStub(channel)
        response = stub.GetUploadFileList(
            clouddrive_pb2.GetUploadFileListRequest(getAll=True),
            metadata=(("authorization", f"Bearer {token}"),),
            timeout=10,
        )
        tasks = [_task_dict(task) for task in response.uploadFiles]
        return _apply_upload_speeds(tasks, float(response.globalBytesPerSecond or 0))
    finally:
        channel.close()


def copy_local_file(token: str, source_path: str, destination_dir: str) -> dict[str, Any]:
    """Copy a file visible inside the CD2 container into the configured cloud mount."""
    channel = grpc.insecure_channel(CD2_GRPC_TARGET)
    try:
        stub = clouddrive_pb2_grpc.CloudDriveFileSrvStub(channel)
        result = stub.CopyFile(
            clouddrive_pb2.CopyFileRequest(
                theFilePaths=[str(source_path)],
                destPath=str(destination_dir),
                conflictPolicy=clouddrive_pb2.CopyFileRequest.Skip,
            ),
            metadata=(("authorization", f"Bearer {token}"),),
            timeout=60,
        )
        return {"success": bool(result.success), "error": str(result.errorMessage or ""), "paths": list(result.resultFilePaths)}
    finally:
        channel.close()


def grpc_error_reason(error: grpc.RpcError) -> tuple[int, str]:
    code = error.code()
    if code == grpc.StatusCode.UNAUTHENTICATED:
        return 401, "CD2 拒绝了令牌，请检查令牌是否有效"
    if code == grpc.StatusCode.PERMISSION_DENIED:
        return 403, "令牌没有获取传输任务的权限"
    if code == grpc.StatusCode.UNAVAILABLE:
        return 503, "无法连接 CD2（clouddrive2:19798），请检查容器网络和服务状态"
    if code == grpc.StatusCode.DEADLINE_EXCEEDED:
        return 504, "CD2 响应超时，请稍后重试"
    return 502, f"CD2 请求失败（{code.name}）"
