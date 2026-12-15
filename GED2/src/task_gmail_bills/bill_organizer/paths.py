"""設定與資料檔的位置。"""

from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "task_gmail_bills"
STATE_FILE = CONFIG_DIR / "state.json"

# 預設輸出根目錄：專案根目錄下的 var/task_gmail_bills/（與 var/headline 一致，不進 git）
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUTPUT = PROJECT_ROOT / "var" / "task_gmail_bills"
