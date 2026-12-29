"""兼容垫片：实现已迁入 core.transfer.cd2_proto（P0 核心抽取）。"""
import sys as _sys

import core.transfer.cd2_proto as _core_module
from core.transfer.cd2_proto import *  # noqa: F401,F403

_sys.modules[__name__] = _core_module
