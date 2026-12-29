"""兼容垫片：实现已迁入 core.channels.re0_login（P0 核心抽取）。"""
import sys as _sys
from core.channels.re0_login import *  # noqa: F401,F403
from core.channels.re0_login import __dict__ as _core_dict  # noqa: F401
import core.channels.re0_login as _core_module
_sys.modules[__name__] = _core_module
