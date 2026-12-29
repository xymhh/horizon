"""兼容垫片：实现已迁入 core.channels.sites（P0 核心抽取）。"""
import sys as _sys
from core.channels.sites import *  # noqa: F401,F403
from core.channels.sites import __dict__ as _core_dict  # noqa: F401
import core.channels.sites as _core_module
_sys.modules[__name__] = _core_module
