"""帳單整理程式：從 Gmail 找出雲端服務帳單，下載或擷取後依規則命名、分月存放。"""

__version__ = "0.1.0"

import sys
from pathlib import Path

# Gmail 與登入用專案共用的 src/google_api/；bill_organizer 是以 src/task_gmail_bills 為 sys.path 載入的，
# 所以把專案根目錄也加進去
_ROOT = str(Path(__file__).resolve().parents[3])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
