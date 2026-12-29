"""应用服务组装：各用例 mixin + 状态，构成完整 HorizonServices。"""
from __future__ import annotations

from core.app.auth import AuthMixin
from core.app.channel_actions import ChannelActionsMixin
from core.app.channel_sync import ChannelSyncMixin
from core.app.connections import ConnectionsMixin
from core.app.download import DownloadMixin
from core.app.identification import IdentificationMixin
from core.app.search_transfer import SearchTransferMixin
from core.app.settings import Settings
from core.app.settings_service import SettingsServiceMixin
from core.app.state import ServiceState
from core.app.subscriptions import SubscriptionsMixin
from core.app.task_center import TaskCenterMixin
from core.app.upload import UploadMixin
from core.app.workers import WorkersMixin
from typing import Any


class HorizonServices(
    AuthMixin, DownloadMixin, UploadMixin, WorkersMixin, ChannelSyncMixin,
    TaskCenterMixin, SearchTransferMixin, ConnectionsMixin, SubscriptionsMixin,
    IdentificationMixin, ChannelActionsMixin, SettingsServiceMixin, ServiceState,
):
    """视界应用服务：搜索转存、频道监控、任务调度、识别、缺集等用例。"""

    def __init__(self, settings: Settings, channel_db: Any, clients: dict[str, Any]) -> None:
        ServiceState.__init__(self, settings, channel_db, clients)
