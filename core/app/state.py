"""应用服务状态：原 main.py 模块级全局全部收口到实例，构造注入。

配置来自强类型 Settings，外部能力（渠道/下载/上传/识别/HTTP 异常类型）
由适配器组装时注入 clients；领域纯函数直接引用 domain 层。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from core.app.runtime_stats import Operation
from core.app.settings import Settings
from core.domain import catalog as _catalog
from core.domain import dedupe as _dedupe
from core.domain import media as _media
from core.domain import subscription as _subscription
from core.domain import task as _task
from core.domain import title as _title


class ServiceState:
    """全部运行时状态的唯一归属；用例服务 mixin 通过 self 访问。"""

    def __init__(self, settings: Settings, channel_db: Any, clients: dict[str, Any]) -> None:
        self.settings = settings
        self.environ = settings.environ
        for name, client in clients.items():
            setattr(self, name, client)
        self.Operation = Operation
        # 与 app 模块同源的标准库引用（测试 patch 模块属性时生效）
        self.shutil = shutil
        self.os = os
        self.secrets = secrets
        self.json = json
        self.asyncio = asyncio
        self.time = time
        self.datetime = datetime
        self.timezone = timezone
        self.transfer_allowed = _subscription.transfer_allowed
        self.episode_already_in_library = _dedupe.episode_already_in_library
        for module in (_media, _title, _task, _catalog):
            for name in dir(module):
                if not name.startswith("__"):
                    setattr(self, name, getattr(module, name))
        self.BASE_DIR = settings.base_dir

        self.DATA_DIR = settings.data_dir

        self.CONFIG_DIR = settings.config_dir

        self.CREDENTIALS_FILE = self.CONFIG_DIR / "channel_credentials.json"

        self.GOPEED_BASE_URL = settings.gopeed_base_url

        self.GOPEED_TOKEN = settings.gopeed_token

        self.CHANNEL_CACHE_TTL = 300  # TG 频道名/最新消息缓存 5 分钟

        self.CHANNEL_ERROR_CACHE_TTL = 60

        self.MOCK_DATA = settings.mock_data

        self.ADMIN_PASSWORD = settings.admin_password

        self.ADMIN_USERNAME = settings.admin_username

        self.ADMIN_AUTH_FILE = self.CONFIG_DIR / "admin_auth.json"

        self.SESSION_SECRET = settings.session_secret

        self.CD2_TOKEN_FILE = settings.cd2_token_file

        self.GOPEED_DOWNLOAD_PATH = "/app/Downloads"

        self.DOWNLOADS_DIR = settings.downloads_dir

        self.CD2_DOWNLOADS_PATH = settings.cd2_downloads_path

        self.PHASE1_STATE_FILE = settings.phase1_state_file

        self.CHANNEL_DB_FILE = settings.channel_db_file

        self.CHANNEL_DB = channel_db

        self.APP_REVISION = settings.app_revision

        self.WORKERS = {key: self.Operation() for key in ("media", "download_scheduler", "channels", "ttd")}

        self.DEPENDENCIES = {key: self.Operation() for key in ("gopeed_tasks", "cd2_uploads", "115_uploads")}

        self.DEFAULT_SETTINGS: dict[str, Any] = {
            "enable_channel_monitor": True,
            "monitor_channels": "",
            "max_downloads": 5,
            "max_uploads": 2,
            "disk_reserve_gb": 20,
            "cd2_upload_dir": "/CloudNAS/TTD/频道",
            "ai_identification_enabled": False,
            "ai_api_base_url": "",
            "ai_api_key": "",
            "ai_model": "",
            **self.channel_ai.DEFAULTS,
            "tmdb_auto_match_enabled": True,
        }

        self.LEGACY_SETTING_KEYS = {"subscription_whitelist", "subscription_blacklist", "use_ttd_whitelist", "use_ttd_subscriptions", "proxy_url", "dry_run", "unlock_budget"}

        self.MOCK_SETTINGS: dict[str, Any] = dict(self.DEFAULT_SETTINGS)

        self.MOCK_QUEUES = [
            {"title": "凡人修仙传", "year": 2023, "season": 3, "episode": 126, "tmdb_id": 210714, "planned_name": "凡人修仙传 年番 第126集", "size": 2147483648, "status": "downloading", "gopeed_task_id": "mock-task-1"},
            {"title": "凡人修仙传", "year": 2023, "season": 3, "episode": 125, "tmdb_id": 210714, "planned_name": "凡人修仙传 年番 第125集", "size": 2013265920, "status": "done"},
            {"title": "灵笼", "year": 2019, "season": 2, "episode": 8, "tmdb_id": 81897, "planned_name": "灵笼 第二季 第8集", "size": 1610612736, "status": "pending_download"},
            {"title": "仙逆", "year": 2023, "season": 1, "episode": 92, "tmdb_id": 220044, "planned_name": "仙逆 第92集", "size": 1879048192, "status": "done"},
            {"title": "牧神记", "year": 2024, "season": 1, "episode": 61, "tmdb_id": 252940, "planned_name": "牧神记 第61集", "size": 2684354560, "status": "downloading", "gopeed_task_id": "mock-task-2"},
            {"title": "斗破苍穹", "year": 2017, "season": 5, "episode": 78, "tmdb_id": 74279, "planned_name": "斗破苍穹 年番 第78集", "size": 1395864371, "status": "failed", "error": "下载连接中断"},
            {"title": "大主宰", "year": 2023, "season": 1, "episode": 45, "tmdb_id": 221476, "planned_name": "大主宰 第45集", "size": 1744830464, "status": "pending_upload"},
            {"title": "星际穿越", "year": 2014, "season": 0, "episode": 0, "tmdb_id": 157336, "planned_name": "星际穿越", "size": 5368709120, "status": "done"},
        ]

        self.MOCK_GOPEED_TASKS = {
            "mock-task-1": {"downloaded": 1503238553, "speed": 4.2 * 1024 * 1024},
            "mock-task-2": {"downloaded": 805306368, "speed": 2.7 * 1024 * 1024},
        }

        self.MOCK_PENDING = [
            {"id": "p1", "name": "凡人修仙传 年番", "episode": 126, "size": 2147483648, "candidate_size": 2415919104, "status": "waiting", "settle_at": (datetime.now(timezone.utc) + timedelta(minutes=18)).isoformat()},
            {"id": "p2", "name": "灵笼 第二季", "episode": 8, "size": 1610612736, "candidate_size": 0, "status": "waiting", "settle_at": (datetime.now(timezone.utc) + timedelta(minutes=42)).isoformat()},
        ]

        self._login_fails: dict[str, list[float]] = {}

        self._tg_pending: dict[str, Any] = {}

        self.GOPEED_SUBMIT_STALE_SECONDS = 600

        self._upload_seen: dict[str, float] = {}

        self._upload_done_events: list[tuple[float, int]] = []

        self.UPLOAD_EST_WINDOW = 900  # 15 分钟

        self._cd2_dir_cache: dict[str, Any] = {"at": 0.0, "dir": self.DEFAULT_SETTINGS["cd2_upload_dir"]}

        self._TASK_CREATE_LOCK = asyncio.Lock()

        self._EPISODE_START_LOCK = asyncio.Lock()

        self._TRANSFER_INFLIGHT: set[str] = set()

        self._TASK_WORKER: asyncio.Task | None = None

        self._DOWNLOAD_SCHEDULER_WORKER: asyncio.Task | None = None

        self.EPISODE_COMPARE_WINDOW_SECONDS = 300

        self.GOPEED_QUARK_EXTENSION_ID = "Gwkang@gopeed-extension-quark"

        self.GOPEED_QUARK_EXTENSION_IDS = (self.GOPEED_QUARK_EXTENSION_ID, "muyan556@gopeed-extension-quark")

        self.GOPEED_QUARK_FILE_LIMIT = 2000

        self._FETCH_EMBY_MISSING = object()

        self.VIDEO_SUFFIXES = {".mkv", ".mp4", ".mov", ".m4v", ".ts", ".avi", ".webm", ".wmv", ".flv"}

        self._115_folder_id_cache: dict[str, str] = {}

        self._CHANNEL_AUTO_WORKER: asyncio.Task | None = None

        self._channel_cache: dict[str, Any] = {"key": None, "at": 0.0, "ttl": 0, "data": {}}

        self._channel_lock = asyncio.Lock()

        self._channel_db_task: asyncio.Task | None = None

        self._channel_db_last_started = 0.0

        self._channel_db_lock = asyncio.Lock()

        self._unmatched_tmdb_task: asyncio.Task | None = None

        self._tmdb_name_task: asyncio.Task | None = None

        self._tmdb_name_last_started = 0.0

        self.TG_SESSION_WORK_ROOT = settings.tg_session_work_root

        self.TASK_CENTER_STATUS_LABELS = {
            "downloading": "下载中", "pending_download": "排队中", "ready": "排队下载", "wait": "排队下载", "pause": "已暂停",
            "uploading": "上传中", "pending_upload": "排队上传", "failed": "失败", "error": "失败",
            "pending_reconciliation": "提交对账中",
        }

        self.SENSITIVE_KEYS = {"quark_bot_token", "gopeed_token", "ai_api_key", "cd2_api_token"}

        self._SETTINGS_LOCK = asyncio.Lock()

        self._MANUAL_INBOX_LOCK = asyncio.Lock()

        self.SITE_NAMES = {"dian115", "hdhaven", "gying"}

        self.TTD_CONNECTION_FILE = self.CONFIG_DIR / "ttd_connection.json"

        self._TTD_SYNC_WORKER: asyncio.Task | None = None

        self._CHANNEL_MATCH_CACHE: dict[str, tuple[float, dict[str, Any] | None]] = {}

        self._CHANNEL_MATCH_INFLIGHT: dict[str, asyncio.Future] = {}

        self._IDENTIFICATION_RATE_LOCK = threading.Lock()

        self._IDENTIFICATION_RATE_NEXT: dict[str, float] = {}

        self._recognizer: self.channel_ai.TitleRecognizer | None = None

        self._IDENTIFICATION_JOB_LOCK = asyncio.Lock()

        self._IDENTIFICATION_JOB_ID = 0

        self._IDENTIFICATION_ACTIVE = False

        self._unmatched_tmdb_last_started = 0.0

        self._CHANNEL_CHECK_TASK: asyncio.Task | None = None

        self.INVALID_SHARE_RE = re.compile(r"(?:404|not found|link.{0,12}(?:invalid|expired)|invalid.{0,12}(?:link|share)|expired.{0,12}(?:link|share)|分享.{0,8}(?:失效|无效|不存在)|链接.{0,8}(?:失效|无效|不存在))", re.IGNORECASE)
