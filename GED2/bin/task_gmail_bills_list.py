#!/usr/bin/env python3
"""只連線 Gmail 列出有哪些帳單信（不下載附件、不改狀態）。

設定檔同 task_gmail_bills_fetch.py（etc/task_gmail_bills.yaml）。
"""

import os
import sys
from pathlib import Path

# 不是用專案 .venv 的 Python 執行時（例如直接 ./bin/xxx.py 走到系統 python3），
# 改用 .venv/bin/python 重新執行，否則會缺 PyYAML 等套件
VENV_PYTHON = Path(__file__).resolve().parent.parent / ".venv/bin/python"
if VENV_PYTHON.exists() and Path(sys.prefix).resolve() != VENV_PYTHON.parent.parent.resolve():
    os.execv(VENV_PYTHON, [str(VENV_PYTHON), *sys.argv])

sys.argv.insert(1, "--list")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from task_gmail_bills_fetch import main

if __name__ == "__main__":
    sys.exit(main())
