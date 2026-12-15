#!/usr/bin/env python3
"""一鍵程式：停止背景執行中的 task_drive_dump（會存好進度再結束，下次從中斷處繼續）

實作在 src/task_drive_dump/kill.py；請在 CTNotebook 根目錄執行（設定讀 etc/task_drive_dump.yaml）。
"""

import os
import runpy
import sys
from pathlib import Path

# 不是用專案 .venv 的 Python 執行時（例如直接 ./bin/xxx.py 走到系統 python3），
# 改用 .venv/bin/python 重新執行，否則會缺 PyYAML 等套件
VENV_PYTHON = Path(__file__).resolve().parent.parent / ".venv/bin/python"
if VENV_PYTHON.exists() and Path(sys.prefix).resolve() != VENV_PYTHON.parent.parent.resolve():
    os.execv(VENV_PYTHON, [str(VENV_PYTHON), *sys.argv])

SCRIPT = Path(__file__).resolve().parent.parent / "src/task_drive_dump/kill.py"
sys.argv[0] = str(SCRIPT)
sys.path.insert(0, str(SCRIPT.parent))
runpy.run_path(str(SCRIPT), run_name="__main__")
