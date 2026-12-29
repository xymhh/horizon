"""workers（core/app 用例服务，P0.5 从 backend/main.py 下沉，行为零变化）。"""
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


class WorkersMixin:
    async def stop_media_task_worker(self) -> None:
        workers = [task for task in (self._TASK_WORKER, self._DOWNLOAD_SCHEDULER_WORKER, self._CHANNEL_AUTO_WORKER, self._TTD_SYNC_WORKER) if task]
        if self._recognizer and self._recognizer.worker and not self._recognizer.worker.done():
            workers.append(self._recognizer.worker)
        if self._unmatched_tmdb_task and not self._unmatched_tmdb_task.done():
            workers.append(self._unmatched_tmdb_task)
        for task in workers:
            task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        self._TASK_WORKER = self._DOWNLOAD_SCHEDULER_WORKER = self._CHANNEL_AUTO_WORKER = self._TTD_SYNC_WORKER = None

    def parse_user_env(self, text: str) -> dict[str, str]:
        """解析 horizon.env:忽略注释/空行,值可含 =,去首尾引号。"""
        out: dict[str, str] = {}
        for line in (text or "").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            if key:
                out[key] = value
        return out

