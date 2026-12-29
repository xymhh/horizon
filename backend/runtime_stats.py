"""兼容垫片：实现已迁入 core.runtime_stats（P0 核心抽取）。"""
import sys as _sys
from core.runtime_stats import *  # noqa: F401,F403
from core.runtime_stats import __dict__ as _core_dict  # noqa: F401
import core.runtime_stats as _core_module
_sys.modules[__name__] = _core_module
