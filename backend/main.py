"""独立版适配器组装根（composition root）：只组装，不写业务。

业务在 core/app 用例服务，路由在 backend/routes/，外部能力在 core/infra。
本模块同时以 __getattr__ 把 services 属性转发出来，兼容旧引用方式。
"""
from __future__ import annotations

import os
import secrets  # noqa: F401  测试与旧引用兼容
import shutil  # noqa: F401
from datetime import datetime, timezone  # noqa: F401
from pathlib import Path

import grpc
import httpx
from fastapi import FastAPI, HTTPException, Request  # noqa: F401
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from backend.routes import (
    auth, channel_actions, connections, discover, identification,
    search_transfer, settings_service as settings_routes, subscriptions, task_center, workers,
)
from core import registry
from core.app.services import HorizonServices
from core.app.settings import Settings
from core.infra import ai_identifier as channel_ai
from core.infra import cd2 as cd2_client
from core.infra.channels import gying, hdhaven_login, re0_login
from core.infra.channels import sites as site_channels
from core.infra.quark_check import (
    check_quark_link, peek_quark_link, validate_quark_links_background,
)
from core.infra.sqlite_channel_repo import ChannelDatabase

BASE_DIR = Path(__file__).resolve().parent.parent


def build_settings() -> Settings:
    return Settings(
        base_dir=BASE_DIR,
        data_dir=Path(os.getenv("HORIZON_DATA_DIR", "/data")),
        config_dir=Path(os.getenv("HORIZON_CONFIG_DIR", "/config")),
        gopeed_base_url=os.getenv("GOPEED_BASE_URL", "http://gopeed:9999").rstrip("/"),
        gopeed_token=os.getenv("GOPEED_TOKEN", ""),
        mock_data=os.getenv("MOCK_DATA", "false").lower() in {"1", "true", "yes", "on"},
        admin_password=os.getenv("ADMIN_PASSWORD", ""),
        admin_username=os.getenv("ADMIN_USERNAME", "") or "admin",
        session_secret=os.getenv("SESSION_SECRET", "") or secrets.token_urlsafe(32),
        cd2_token_file=Path(os.getenv("CD2_TOKEN_FILE", "/secrets/cd2_api_token")),
        downloads_dir=Path(os.getenv("DOWNLOADS_DIR", "/app/Downloads")),
        cd2_downloads_path=os.getenv("CD2_DOWNLOADS_PATH", "/mnt/media/downloads").rstrip("/"),
        phase1_state_file=Path(os.getenv("PHASE1_STATE_FILE", "/secrets/phase1_state.json")),
        channel_db_file=Path(os.getenv("CHANNEL_DB_FILE", "/secrets/channel_messages.db")),
        app_revision=os.getenv("HORIZON_GIT_SHA", "unknown"),
        tg_session_work_root=Path(os.getenv("TG_SESSION_WORK_ROOT", "/secrets/tg-sessions")),
        environ=os.environ,
    )


def build_services(settings: Settings) -> HorizonServices:
    # 核心库不直读环境变量，独立版适配器在此注入（默认值与抽取前一致）。
    site_channels.RE0_BASE = os.environ.get("RE0_BASE_URL", "https://re0.me").rstrip("/")
    hdhaven_login._PROXY = os.environ.get("HDHAVEN_PROXY", "").strip() or None
    cd2_client.CD2_GRPC_TARGET = os.getenv("CD2_GRPC_TARGET", "clouddrive2:19798")
    # 扩展点登记：新增渠道/下载器/上传器/识别器在此登记一行，不改编排代码。
    # P1 端口收窄：渠道与下载器登记端口实现（凭据读独立版凭据文件），
    # 现有路由行为不变，新用例（手动搜索）走端口。
    from core.infra.channels.adapter import build_channels
    from core.infra.gopeed import GopeedDownloader
    credentials_file = settings.config_dir / "channel_credentials.json"
    for name, channel in build_channels(
            lambda _site: site_channels.load_credentials(credentials_file)).items():
        if name not in registry.channels:
            registry.channels.register(name, channel)
    if "gopeed" not in registry.downloaders:
        registry.downloaders.register(
            "gopeed", GopeedDownloader(settings.gopeed_base_url, settings.gopeed_token))
    if "cd2" not in registry.uploaders:
        registry.uploaders.register("cd2", cd2_client)
    if "ai" not in registry.identifiers:
        registry.identifiers.register("ai", channel_ai)
    clients = {
        "httpx": httpx, "grpc": grpc, "site_channels": site_channels,
        "channel_ai": channel_ai, "cd2_client": cd2_client,
        "hdhaven_login": hdhaven_login, "re0_login": re0_login, "gying": gying,
        "check_quark_link": check_quark_link, "peek_quark_link": peek_quark_link,
        "validate_quark_links_background": validate_quark_links_background,
        "ChannelDatabase": ChannelDatabase, "HTTPException": HTTPException,
    }
    return HorizonServices(settings, ChannelDatabase(settings.channel_db_file), clients)


settings = build_settings()
services = build_services(settings)

app = FastAPI(title="夸克频道监控", version="1.0.0")
app.state.services = services
app.add_middleware(
    SessionMiddleware, secret_key=services.SESSION_SECRET, session_cookie="quark_session",
    same_site="lax", https_only=os.getenv("COOKIE_SECURE", "false").lower() == "true",
    max_age=60 * 60 * 24 * 14,
)
app.add_middleware(
    CORSMiddleware, allow_origins=[], allow_credentials=True,
    allow_methods=["GET", "POST", "PUT"], allow_headers=["*"],
)
for _module in (auth, workers, task_center, settings_routes, search_transfer,
                connections, subscriptions, identification, channel_actions, discover):
    app.include_router(_module.router)


@app.on_event("startup")
async def _startup() -> None:
    await services.start_media_task_worker()


@app.on_event("shutdown")
async def _shutdown() -> None:
    await services.stop_media_task_worker()


DIST = BASE_DIR / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    async def spa(path: str):
        dist_root = DIST.resolve()
        candidate = (dist_root / path).resolve()
        try:
            candidate.relative_to(dist_root)
        except ValueError:
            raise HTTPException(status_code=404, detail="找不到页面")
        if path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(dist_root / "index.html")


def __getattr__(name: str):
    """旧引用兼容：main.X 转发到应用服务实例属性/方法。"""
    return getattr(services, name)
