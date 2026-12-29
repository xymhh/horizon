"""兼容垫片：实现已迁入 core.channel_monitor.ai（P0 核心抽取）。"""
import sys as _sys
from core.channel_monitor.ai import *  # noqa: F401,F403
from core.channel_monitor.ai import __dict__ as _core_dict  # noqa: F401
import core.channel_monitor.ai as _core_module
_sys.modules[__name__] = _core_module
