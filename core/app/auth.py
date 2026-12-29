"""auth（core/app 用例服务，P0.5 从 backend/main.py 下沉，行为零变化）。"""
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


class AuthMixin:
    def mock_channels(self) -> dict[str, dict[str, Any]]:
        now = datetime.now(timezone.utc)
        channel_ids = self.parse_channel_list(str(self.MOCK_SETTINGS.get("monitor_channels") or "")) or ["mock-channel"]
        samples = [
            ("《凡人修仙传》年番 第126集 4K 更新 https://pan.quark.cn/s/mock1", True),
            ("《仙逆》第92集 已更新", False),
            ("《牧神记》第61集 https://pan.quark.cn/s/mock2", True),
        ]
        messages = []
        for index, (text, has_quark) in enumerate(samples * 17):
            title, link, extract_code = self.extract_channel_title_and_link(text)
            messages.append({"id": 5284 - index, "date": (now - timedelta(minutes=12 * index + 4)).isoformat(), "text": text, "title": title, "link": link, "extract_code": extract_code, "has_quark": has_quark})
        messages = messages[:50]
        return {
            channel_id: {
                "title": f"示例频道 {index + 1}", "username": f"demo_{index + 1}",
                "messages": messages, "messages_total": len(messages),
                "last_message_id": messages[0]["id"], "checked_at": now.isoformat(), "status": "online",
            }
            for index, channel_id in enumerate(channel_ids)
        }

    def authenticated(self, request: Any) -> bool:
        return bool(request.session.get("authenticated"))

    def require_auth(self, request: Any) -> None:
        if not self.authenticated(request):
            raise self.HTTPException(status_code=401, detail="请先登录")

    async def read_json_file(self, name: str, fallback: Any) -> Any:
        if self.MOCK_DATA:
            return fallback
        path = self.DATA_DIR / name
        try:
            return json.loads(await asyncio.to_thread(path.read_text, encoding="utf-8"))
        except FileNotFoundError:
            logging.warning("插件数据文件缺失: %s", path)
            return None
        except (json.JSONDecodeError, OSError) as exc:
            logging.warning("无法读取插件数据文件 %s: %s", path, exc)
            return None

    def as_items(self, value: Any, key: str | None = None) -> list[dict[str, Any]]:
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            nested = value.get(key) if key else None
            if isinstance(nested, list):
                return [item for item in nested if isinstance(item, dict)]
            # Some plugin versions persist a map keyed by queue ID.
            return [dict(item, id=item.get("id", item_id)) for item_id, item in value.items() if isinstance(item, dict)]
        return []

    def sanitize_response_for_log(self, value: str, limit: int = 1600) -> str:
        """Keep upstream diagnostics useful while removing common credential values."""
        text = str(value or "")
        for secret in ():
            if secret:
                text = text.replace(secret, "[REDACTED]")
        text = re.sub(
            r'(?i)("?[^"]*(?:access[_-]?token|refresh[_-]?token|token|authorization|cookie|pass|passwd|secret|api[_-]?key)[^"]*"?\s*[:=]\s*)("[^"]*"|[^,\s};&]+)',
            r'\1"[REDACTED]"', text,
        )
        text = re.sub(r"(?i)Bearer\s+[A-Za-z0-9._~+/-]+=*", "Bearer [REDACTED]", text)
        text = re.sub(r"(?i)(cookie:\s*)[^\r\n]+", r"\1[REDACTED]", text)
        text = " ".join(text.split())
        return text[:limit] + ("…" if len(text) > limit else "")

    def _hash_password(self, password: str, salt: str) -> str:
        return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()

    def load_admin_auth(self, path: Path | None = None) -> dict[str, str]:
        path = path or self.ADMIN_AUTH_FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("username") and data.get("salt") and data.get("password_hash"):
                return {k: str(data[k]) for k in ("username", "salt", "password_hash")}
        except (OSError, ValueError):
            pass
        # 首次运行用环境变量里的现有账号播种，避免锁死；之后以本文件为准，与 TTD 无关。
        salt = secrets.token_hex(16)
        auth = {"username": self.ADMIN_USERNAME, "salt": salt, "password_hash": self._hash_password(self.ADMIN_PASSWORD, salt)}
        self.save_admin_auth(auth, path)
        return auth

    def save_admin_auth(self, auth: dict[str, str], path: Path | None = None) -> None:
        path = path or self.ADMIN_AUTH_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(auth, ensure_ascii=False), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(path)

    def verify_admin(self, username: str, password: str, auth: dict[str, str] | None = None) -> bool:
        auth = auth or self.load_admin_auth()
        return bool(password) and hmac.compare_digest(username.strip(), auth["username"]) and hmac.compare_digest(self._hash_password(password, auth["salt"]), auth["password_hash"])

    def update_horizon_env(self, updates: dict[str, str]) -> None:
        path = self.CONFIG_DIR / "horizon.env"
        env = self.parse_user_env(path.read_text(encoding="utf-8")) if path.exists() else {}
        env.update(updates)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(f"{k}={v}\n" for k, v in env.items()), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(path)

