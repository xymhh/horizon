"""settings_service（core/app 用例服务，P0.5 从 backend/main.py 下沉，行为零变化）。"""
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


class SettingsServiceMixin:
    async def reconcile_pending_submissions(self) -> None:
        try:
            await self.reconcile_gopeed_submissions()
        except (OSError, sqlite3.Error) as exc:
            logging.warning("Gopeed pending submission scan failed (%s)", type(exc).__name__)

    def auto_transfer_enabled(self, state: dict[str, Any] | None = None) -> bool:
        state = state or self.read_phase1_state()
        return bool(state.get("preferences", {}).get("auto_transfer_enabled", True))

    def re0_authorized(self, payload: Any) -> bool:
        if isinstance(payload, dict):
            for key in ("authorized", "is_authorized", "logged_in", "connected", "authenticated"):
                value = payload.get(key)
                if isinstance(value, bool):
                    return value
            for key in ("status", "account", "user", "data", "result"):
                if key in payload:
                    value = payload[key]
                    if isinstance(value, str) and key == "status":
                        return value.casefold() in {"authorized", "connected", "ok", "success", "logged_in"}
                    if isinstance(value, (dict, list)):
                        return re0_authorized(value)
        if isinstance(payload, list):
            return any(re0_authorized(value) for value in payload)
        return False

