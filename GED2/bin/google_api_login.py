#!/usr/bin/env python3
"""一鍵程式：登入／登出 etc/google_api.yaml 中的 Google 帳號，或列出各帳號的登入狀態

實作在 src/google_api/login.py；請在 CTNotebook 根目錄執行（設定讀 etc/）。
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

SCRIPT = Path(__file__).resolve().parent.parent / "src/google_api/login.py"
sys.argv[0] = str(SCRIPT)
sys.path.insert(0, str(SCRIPT.parent))
runpy.run_path(str(SCRIPT), run_name="__main__")
