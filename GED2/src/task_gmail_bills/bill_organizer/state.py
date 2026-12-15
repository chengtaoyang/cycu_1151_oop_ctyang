"""本機狀態：檢查點日期、已處理的 message ID、所有帳單紀錄。"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date
from pathlib import Path

from .models import Bill


class State:
    def __init__(self, path: Path):
        self.path = path
        self.checkpoint: date | None = None
        self.processed: dict[str, dict] = {}
        self.bills: dict[str, Bill] = {}
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("checkpoint"):
                self.checkpoint = date.fromisoformat(data["checkpoint"])
            self.processed = data.get("processed", {})
            for d in data.get("bills", []):
                b = Bill.from_dict(d)
                self.bills[b.key] = b

    def is_processed(self, message_id: str) -> bool:
        return message_id in self.processed

    def mark(self, message_id: str, status: str, received: date, note: str = "") -> None:
        self.processed[message_id] = {
            "status": status,
            "received": received.isoformat(),
            **({"note": note} if note else {}),
        }

    def add_bill(self, bill: Bill) -> None:
        self.bills[bill.key] = bill

    def bills_in_month(self, month: str) -> list[Bill]:
        return [b for b in self.bills.values() if b.month == month]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "checkpoint": self.checkpoint.isoformat() if self.checkpoint else None,
            "processed": self.processed,
            "bills": [b.to_dict() for b in sorted(self.bills.values(), key=lambda b: (b.month, b.vendor, b.number))],
        }
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".state-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)
