"""兼容垫片：实现已迁入 core.transfer.cd2_client（P0 核心抽取）。"""
import sys as _sys
from core.transfer.cd2_client import *  # noqa: F401,F403
from core.transfer.cd2_client import __dict__ as _core_dict  # noqa: F401
import core.transfer.cd2_client as _core_module
_sys.modules[__name__] = _core_module
