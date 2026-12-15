"""GitHub：noreply@github.com 寄出（或被轉寄）的「[GitHub] Payment Receipt」收據 PDF。

PDF 提供日期、帳號、Transaction ID、總額；方案明細與訂閱期間從信件內文取，格式比較整齊。
"""

from __future__ import annotations

import re
from datetime import date, datetime

from src.google_api.gmail import Message
from ..models import GITHUB, T_RECEIPT, Bill
from ..naming import parse_money
from . import ParseError

SENDER = "noreply@github.com"
SUBJECT = "[GitHub] Payment Receipt"


def matches(msg: Message) -> bool:
    return SUBJECT in msg.subject


def check(msg: Message) -> None:
    if not msg.pdf_attachments:
        raise ParseError("GitHub 收據信沒有 PDF 附件")


def _en_date(s: str) -> date:
    return datetime.strptime(re.sub(r"\s+", " ", s.strip()), "%b %d, %Y").date()


def parse_items(email_text: str) -> list[dict]:
    """內文格式：「GitHub Copilot Pro+ - month: $39.00 USD」下一行「Nov 6, 2026 - Dec 5, 2026」。"""
    items = []
    pattern = re.compile(
        r"^\s*(?P<name>.+?) - (?P<cycle>month|year): \$(?P<amt>[\d,]+\.\d{2}) (?P<cur>[A-Z]{3})\s*\n"
        r"\s*(?P<start>[A-Z][a-z]{2} \d{1,2}, \d{4}) - (?P<end>[A-Z][a-z]{2} \d{1,2}, \d{4})",
        re.M,
    )
    for m in pattern.finditer(email_text):
        items.append({
            "name": m["name"].removeprefix("GitHub ").strip(),
            "cycle": "月繳" if m["cycle"] == "month" else "年繳",
            "amount": m["amt"],
            "start": _en_date(m["start"]),
            "end": _en_date(m["end"]),
        })
    return items


def parse(pdf_text: str, email_text: str, message_id: str) -> Bill:
    t = re.sub(r"[ \t]+", " ", pdf_text)
    d = re.search(r"Date (\d{4})-(\d{2})-(\d{2})", t)
    acct = re.search(r"Account billed (\S+)", t)
    txn = re.search(r"Transaction ID (\S+)", t)
    total = re.search(r"^Total \$([\d,]+\.\d{2}) ([A-Z]{3})", t, re.M)
    if not (d and acct and txn and total):
        missing = [n for n, m in [("Date", d), ("Account billed", acct),
                                  ("Transaction ID", txn), ("Total", total)] if not m]
        raise ParseError(f"GitHub 收據 PDF 缺少欄位：{', '.join(missing)}")

    paid = date(*map(int, d.groups()))
    items = parse_items(email_text)
    if items:
        start = min(i["start"] for i in items)
        end = max(i["end"] for i in items)
        period = f"{start.isoformat()}~{end.isoformat()}"
        details = "；".join(f"{i['name']}（{i['cycle']}）{i['amount']}" for i in items)
    else:
        start, period, details = paid, "", ""

    return Bill(
        vendor=GITHUB,
        doc_type=T_RECEIPT,
        number=txn.group(1),
        date=paid,
        currency=total.group(2),
        amount=parse_money(total.group(1)),
        description=f"{acct.group(1)}訂閱",
        month=start.strftime("%Y-%m"),
        message_id=message_id,
        period=period,
        details=details,
        account=acct.group(1),
    )
