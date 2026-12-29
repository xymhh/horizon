"""端口层：核心对外部能力的接口定义，infra 实现、app 依赖。"""
from core.ports.channel import ChannelPort, IdentifierPort
from core.ports.drive import DrivePort, LibraryPort
from core.ports.notifier import NotifierPort
from core.ports.repository import ChannelRepositoryPort, SettingsRepositoryPort, TaskRepositoryPort
from core.ports.transfer import DownloaderPort, UploaderPort

__all__ = ["ChannelPort", "IdentifierPort", "DrivePort", "LibraryPort", "NotifierPort",
           "ChannelRepositoryPort", "SettingsRepositoryPort", "TaskRepositoryPort",
           "DownloaderPort", "UploaderPort"]
