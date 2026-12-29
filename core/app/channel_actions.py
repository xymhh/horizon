"""channel_actions（core/app 用例服务，P0.5 从 backend/main.py 下沉，行为零变化）。"""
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


class ChannelActionsMixin:
    def write_phase1_state(self, data: dict[str, Any]) -> None:
        self.PHASE1_STATE_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        import secrets as _secrets
        temporary = self.PHASE1_STATE_FILE.with_name(f".{self.PHASE1_STATE_FILE.name}.{os.getpid()}.{_secrets.token_hex(6)}.tmp")
        try:
            temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.chmod(temporary, 0o600)
            os.replace(temporary, self.PHASE1_STATE_FILE)
            os.chmod(self.PHASE1_STATE_FILE, 0o600)
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass

    def transfer_match_candidates(self, payload: Any) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        if isinstance(payload, list):
            for value in payload: found.extend(transfer_match_candidates(value))
        elif isinstance(payload, dict):
            if any(key in payload for key in ("status", "state", "error", "error_message", "planned_name", "name", "url", "link", "gopeed_task_id")):
                found.append(payload)
            for key, value in payload.items():
                if isinstance(value, (dict, list)) and key not in {"params", "settings"}:
                    found.extend(transfer_match_candidates(value))
        return found

    def transfer_candidate_matches(self, item: dict[str, Any], request_data: dict[str, Any]) -> bool:
        url = str(request_data.get("url") or "").strip()
        title = self.normalize_media_name(str(request_data.get("title") or ""))
        values = [str(value) for value in item.values() if isinstance(value, (str, int, float))]
        if url and any(url in value or value in url for value in values if value):
            return True
        return bool(title and any(title in self.normalize_media_name(value) for value in values if value))

    async def inspect_transfer_request(self, request_data: dict[str, Any]) -> dict[str, Any]:
        return {"status": str(request_data.get("status") or "processing"), "message": str(request_data.get("message") or "正在处理")}

