"""帳單紀錄的資料結構。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal

# 廠商代碼（同時是檔名開頭）
AWS = "AWS"
WORKSPACE = "GoogleWorkspace"
GCP = "GoogleCloud"
TWCONNECT = "台灣連線"
GITHUB = "GitHub"

VENDOR_LABELS = {
    AWS: "AWS",
    WORKSPACE: "Google Workspace",
    GCP: "Google Cloud",
    TWCONNECT: "台灣連線",
    GITHUB: "GitHub",
}

# 文件類型
T_INVOICE = "Invoice"
T_STATEMENT = "月結單"
T_EINVOICE = "電子發票"
T_RECEIPT = "收據"


@dataclass
class Bill:
    vendor: str
    doc_type: str
    number: str  # 顯示用編號，例如 5728509684
    date: date  # 檔名用日期（invoice／月結單／發票開立日）
    currency: str
    amount: Decimal
    description: str  # 檔名中的說明
    month: str  # 存放資料夾 YYYY-MM
    message_id: str
    filename: str = ""
    period: str = ""  # 帳單期間，例如 2026-10-01~2026-10-31
    details: str = ""  # HTML 總覽中的明細
    account: str = ""  # 網域、帳戶或 Payer ID
    profile_id: str = ""  # Google 付款資料 ID（帳單編號）

    @property
    def key(self) -> str:
        return f"{self.vendor}|{self.doc_type}|{self.number}"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["date"] = self.date.isoformat()
        d["amount"] = str(self.amount)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Bill":
        d = dict(d)
        d["date"] = date.fromisoformat(d["date"])
        d["amount"] = Decimal(d["amount"])
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class Failure:
    message_id: str
    received: str
    subject: str
    reason: str


@dataclass
class RunResult:
    new_bills: list[Bill] = field(default_factory=list)
    duplicates: int = 0
    ignored: int = 0
    failures: list[Failure] = field(default_factory=list)
