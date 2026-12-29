"""Keep pytest collection and individual cases away from deployed Horizon state."""
import os
import tempfile
from pathlib import Path

import pytest


# main opens SQLite at import time, before any test fixture is active.
def pytest_configure(config):
    directory = tempfile.TemporaryDirectory(prefix="horizon-tests-")
    config.add_cleanup(directory.cleanup)
    root = Path(directory.name)
    env = pytest.MonkeyPatch()
    config.add_cleanup(env.undo)
    for key, value in {
        "HORIZON_CONFIG_DIR": root / "config", "HORIZON_DATA_DIR": root / "data",
        "CHANNEL_DB_FILE": root / "channels.db", "PHASE1_STATE_FILE": root / "state.json",
        "CD2_TOKEN_FILE": root / "cd2.token", "DOWNLOADS_DIR": root / "downloads",
        "GOPEED_TOKEN": "", "ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": "",
        "COOKIE_SECURE": "false", "MOCK_DATA": "false",
    }.items():
        env.setenv(key, str(value))


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    from backend import main

    for key, value in {
        "CONFIG_DIR": tmp_path, "DATA_DIR": tmp_path / "data",
        "ADMIN_AUTH_FILE": tmp_path / "admin_auth.json",
        "CREDENTIALS_FILE": tmp_path / "credentials.json",
        "TTD_CONNECTION_FILE": tmp_path / "ttd.json",
        "PHASE1_STATE_FILE": tmp_path / "state.json",
        "DOWNLOADS_DIR": tmp_path / "downloads",
        "CD2_TOKEN_FILE": tmp_path / "cd2.token",
        "CHANNEL_DB_FILE": tmp_path / "channels.db",
        "WORKERS": {key: main.Operation() for key in main.WORKERS},
        "DEPENDENCIES": {key: main.Operation() for key in main.DEPENDENCIES},
        "_login_fails": {}, "ADMIN_USERNAME": "test-admin",
        "ADMIN_PASSWORD": main.secrets.token_urlsafe(20),
    }.items():
        monkeypatch.setattr(main.services, key, value)
    main.DOWNLOADS_DIR.mkdir()
    # 测活走真实夸克接口，测试里一律视为有效，避免假链接被判失效
    monkeypatch.setattr(main.services, "check_quark_link", lambda url, password="": True)
    monkeypatch.setattr(main.services, "CHANNEL_DB", main.ChannelDatabase(main.CHANNEL_DB_FILE))
