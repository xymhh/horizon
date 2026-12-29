#!/usr/bin/env python3
"""把仓库 core/ 打包进 MP 插件目录（生成物 horizon_core/，不进 git）。

用法：python3 mp-plugin/scripts/build_mp_plugin.py
改 core 后重跑一条命令即可，不手工复制。见 docs/adr/0002。
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "core"
DEST = ROOT / "mp-plugin" / "plugins.v3" / "horizon" / "horizon_core"
# 插件不需要的 core 部分：频道监控/任务工人等独立版编排（P2 起按需放开）
EXCLUDE_FILES = {
    "app/channel_sync.py", "app/workers.py", "app/task_center.py",
    "app/identification.py", "app/subscriptions.py", "app/auth.py",
    "app/connections.py", "app/settings_service.py", "app/channel_actions.py",
    "app/download.py", "app/upload.py", "app/search_transfer.py",
    "app/state.py", "app/services.py", "app/settings.py",
    "infra/sqlite_channel_repo.py", "infra/ai_identifier.py", "infra/cd2.py",
}
EXCLUDE_DIRS = {"infra/cd2_proto", "__pycache__"}


def main() -> int:
    if DEST.exists():
        shutil.rmtree(DEST)
    copied = 0
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel in EXCLUDE_FILES or any(rel.startswith(d + "/") for d in EXCLUDE_DIRS):
            continue
        target = DEST / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        text = path.read_text(encoding="utf-8")
        # 包名 core → horizon_core，避免与宿主/其它插件的 core 包冲突
        text = re.sub(r"(?m)^(\s*(?:from|import)\s+)core(?=[.\s])",
                      r"\1horizon_core", text)
        target.write_text(text, encoding="utf-8")
        copied += 1
    # 保证每层是包
    for path in [DEST, *DEST.rglob("*")]:
        if path.is_dir() and not (path / "__init__.py").exists():
            (path / "__init__.py").write_text("", encoding="utf-8")
    print(f"已打包 core → {DEST.relative_to(ROOT)}（{copied} 个文件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
