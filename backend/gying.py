"""兼容垫片：实现已迁入 core.channels.gying（P0 核心抽取）。"""
import sys as _sys
from core.channels.gying import *  # noqa: F401,F403
from core.channels.gying import __dict__ as _core_dict  # noqa: F401
import core.channels.gying as _core_module
_sys.modules[__name__] = _core_module
