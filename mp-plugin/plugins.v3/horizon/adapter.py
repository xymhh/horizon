"""MP 适配器组装根：插件配置 dict → core 用例服务。只做翻译，不写业务。

core 打包后以 horizon_core 包名随插件分发（见 docs/adr/0002），
本地开发未打包时回落仓库 core 包，两条路径行为一致。
"""
from __future__ import annotations

import os
import sys
from typing import Any

# MP 插件加载器不把插件目录放进 sys.path，打包的 horizon_core 在同目录，手动补上
_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)

try:  # 打包产物
    from horizon_core.app.manual_search import ManualSearchService
    from horizon_core.infra.channels.adapter import build_channels
    from horizon_core.infra.drive115 import Cookie115Drive
    from horizon_core.infra.gopeed import GopeedDownloader
    from horizon_core.ports.channel import ChannelSearchRequest, ResourceItem
except ImportError:  # 仓库内开发/测试
    from core.app.manual_search import ManualSearchService
    from core.infra.channels.adapter import build_channels
    from core.infra.drive115 import Cookie115Drive
    from core.infra.gopeed import GopeedDownloader
    from core.ports.channel import ChannelSearchRequest, ResourceItem

__all__ = ["build_service", "ChannelSearchRequest", "ResourceItem", "masked_config"]

# 插件配置里属于渠道凭据的键（与 core CREDENTIAL_KEYS 对齐的子集 + 开关）
CREDENTIAL_KEYS = [
    "gying_username", "gying_password", "gying_cookie", "gying_enabled",
    "re0_username", "re0_password", "re0_cookie",
    "re0_client_secret", "re0_access_token", "re0_refresh_token", "re0_enabled",
    "dian115_email", "dian115_password", "dian115_cookie", "dian115_enabled",
    "hdhaven_username", "hdhaven_password", "hdhaven_cookie", "hdhaven_enabled",
    "max_unlock_points", "dian115_max_unlock_points", "hdhaven_max_unlock_points",
]
SECRET_KEYS = {k for k in CREDENTIAL_KEYS
               if k.endswith(("_password", "_cookie", "_secret", "_token"))}


def masked_config(config: dict[str, Any]) -> dict[str, Any]:
    """配置脱敏视图：密钥只报是否已配置，绝不回显值。"""
    out: dict[str, Any] = {}
    for key, value in (config or {}).items():
        if key in SECRET_KEYS or key in {"pan115_cookie", "gopeed_token"}:
            out[key] = ""
            out[key + "_configured"] = bool(str(value or "").strip())
        else:
            out[key] = value
    return out


def build_service(config: dict[str, Any]) -> ManualSearchService:
    config = config or {}

    # 自动转存接入时按渠道读各自上限（max_unlock_points / dian115_ / hdhaven_），手动转存不受限
    def params_for(_site: str) -> dict[str, Any]:
        return {k: config.get(k, "") for k in CREDENTIAL_KEYS}

    channels = build_channels(params_for)
    downloader = GopeedDownloader(
        str(config.get("gopeed_url") or "http://gopeed:9999"),
        str(config.get("gopeed_token") or ""),
    )
    drive = Cookie115Drive(lambda: str(config.get("pan115_cookie") or ""))
    return ManualSearchService(
        channels, downloader, drive,
        target_115=str(config.get("target_115") or "/Alist/影视/MP/转存"),
        quark_path=str(config.get("quark_path") or "/app/Downloads/mp-incoming"),
    )
