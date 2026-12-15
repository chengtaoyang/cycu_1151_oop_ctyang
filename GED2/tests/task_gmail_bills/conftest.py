import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src" / "task_gmail_bills"))

FIXTURES = Path(__file__).parent / "fixtures"
# 真實帳單範例：用 BILLS_SAMPLES 指定資料夾，預設 var/task_gmail_bills/2026-10/（找不到時相關測試會略過）
SAMPLE_BILLS = Path(os.environ.get("BILLS_SAMPLES", REPO / "var" / "task_gmail_bills" / "2026-10")).expanduser()
