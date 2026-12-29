"""强类型配置：适配器从宿主环境构建后注入，核心内不读 env/文件。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    data_dir: Path = Path("/data")
    config_dir: Path = Path("/config")
    gopeed_base_url: str = "http://gopeed:9999"
    gopeed_token: str = ""
    mock_data: bool = False
    admin_password: str = ""
    admin_username: str = "admin"
    session_secret: str = ""
    cd2_token_file: Path = Path("/secrets/cd2_api_token")
    downloads_dir: Path = Path("/app/Downloads")
    cd2_downloads_path: str = "/mnt/media/downloads"
    phase1_state_file: Path = Path("/secrets/phase1_state.json")
    channel_db_file: Path = Path("/secrets/channel_messages.db")
    app_revision: str = "unknown"
    tg_session_work_root: Path = Path("/secrets/tg-sessions")
    environ: Mapping[str, str] = field(default_factory=dict)
