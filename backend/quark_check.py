"""兼容垫片：实现已迁入 core.transfer.quark_check（P0 核心抽取）。"""
import sys as _sys
from core.transfer.quark_check import *  # noqa: F401,F403
from core.transfer.quark_check import __dict__ as _core_dict  # noqa: F401
import core.transfer.quark_check as _core_module
_sys.modules[__name__] = _core_module
