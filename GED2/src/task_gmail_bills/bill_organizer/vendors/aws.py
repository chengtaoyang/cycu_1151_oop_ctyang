"""AWS：invoicing@aws.com 寄出（或被轉寄）的 Invoice PDF。"""

from __future__ import annotations

import re
from datetime import date, datetime

from src.google_api.gmail import Message
from ..models import AWS, T_INVOICE, Bill
from ..naming import parse_money
from . import Ignore, ParseError

SUBJECT = "Amazon Web Services Invoice Available"


def matches(msg: Message) -> bool:
    return msg.sender == "invoicing@aws.com" or "Amazon Web Services" in msg.subject


def check(msg: Message) -> None:
    if SUBJECT not in msg.subject:
        # 例如「Tax Invoice Available」：稅務發票需至 Billing Console 下載，MVP 不處理
        raise Ignore("非 AWS Invoice 通知")
    if not msg.pdf_attachments:
        raise ParseError("AWS Invoice 信沒有 PDF 附件")


def _norm(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r" ,", ",", text)


def _en_date(s: str) -> date:
    return datetime.strptime(s.strip(), "%B %d, %Y").date()


def parse(text: str, message_id: str) -> Bill:
    t = _norm(text)
    num = re.search(r"Invoice Number:\s*(\d+)", t)
    inv_date = re.search(r"Invoice Date:\s*([A-Z][a-z]+ \d{1,2}, \d{4})", t)
    total = re.search(r"Total for this invoice\s+([A-Z]{3})\s+([\d,]+\.\d{2})", t)
    acct = re.search(r"Account number:.*?\b(\d{12})\b", t, re.S)
    period = re.search(r"billing period ([A-Z][a-z]+ \d{1,2}) - ([A-Z][a-z]+ \d{1,2}), (\d{4})", t)
    if not (num and inv_date and total and acct and period):
        missing = [n for n, m in [("Invoice Number", num), ("Invoice Date", inv_date),
                                  ("Total", total), ("Account", acct), ("billing period", period)] if not m]
        raise ParseError(f"AWS PDF 缺少欄位：{', '.join(missing)}")

    year = period.group(3)
    start = _en_date(f"{period.group(1)}, {year}")
    end = _en_date(f"{period.group(2)}, {year}")
    # Summary 區塊中第一個獨立的 Charges／Tax 行
    charges = re.search(r"^ ?Charges USD ([\d,]+\.\d{2})", t, re.M)
    tax = re.search(r"^ ?Tax USD ([\d,]+\.\d{2})", t, re.M)
    details = []
    if charges:
        details.append(f"費用 {charges.group(1)}")
    if tax:
        details.append(f"稅 {tax.group(1)}")

    return Bill(
        vendor=AWS,
        doc_type=T_INVOICE,
        number=num.group(1),
        date=_en_date(inv_date.group(1)),
        currency=total.group(1),
        amount=parse_money(total.group(2)),
        description=f"帳戶{acct.group(1)}_{start.month}月月結單",
        month=start.strftime("%Y-%m"),
        message_id=message_id,
        period=f"{start.isoformat()}~{end.isoformat()}",
        details=" ＋ ".join(details),
        account=acct.group(1),
    )
