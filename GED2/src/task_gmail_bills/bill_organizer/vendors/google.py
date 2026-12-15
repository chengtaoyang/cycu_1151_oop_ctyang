"""Google Workspace／Google Cloud：payments-noreply@google.com 寄出的月結單 PDF。

統一發票（GUI）通知信一律略過，只保留月結單。
"""

from __future__ import annotations

import re
from datetime import date

from src.google_api.gmail import Message
from ..models import GCP, T_STATEMENT, WORKSPACE, Bill
from ..naming import parse_money
from . import Ignore, ParseError

SENDER = "payments-noreply@google.com"


def matches(msg: Message) -> bool:
    return msg.sender == SENDER


def vendor_of(msg: Message) -> str:
    """依主旨判斷產品；不是 Workspace／Cloud 的（YouTube、計費通知…）一律略過。"""
    if not msg.pdf_attachments:
        raise Ignore("Google 付款通知但沒有 PDF 附件")
    s = msg.subject
    if is_gui_subject(s):
        raise Ignore("統一發票通知（只保留月結單）")
    if "Google Workspace" in s:
        return WORKSPACE
    if "Google Cloud" in s:
        return GCP
    raise Ignore(f"非 Workspace／Cloud 的 Google 帳單：{s}")


_GUI_NO = re.compile(r"\b([A-Z]{2})-(\d{8})\b")


def is_gui_subject(subject: str) -> bool:
    return "統一發票" in subject or "(GUI)" in subject


def is_gui(text: str) -> bool:
    """PDF 內容是雲端發票開立通知（保險起見，主旨沒認出時再用內容判斷）。"""
    return bool(_GUI_NO.search(text)) and ("發票" in text)


def _labeled(text: str, label: str) -> str | None:
    """取出版面中「標籤 / 點線 / 值」三行結構的值。"""
    m = re.search(rf"{label}\s*\n\s*\.{{5,}}\s*\n\s*(\S+)", text)
    return m.group(1) if m else None


def _zh_date(s: str) -> date:
    y, mth, d = re.match(r"(\d{4})年(\d{1,2})月(\d{1,2})日", s).groups()
    return date(int(y), int(mth), int(d))


def _line_items(text: str) -> list[str]:
    """第 2 頁的訂閱明細：名稱、說明、間隔、數量、金額（以 2 個以上空白分欄）。"""
    items = []
    for line in text.splitlines():
        cols = re.split(r"\s{2,}", line.strip())
        if len(cols) == 5 and re.fullmatch(r"\d+", cols[3]) and re.fullmatch(r"[\d,]+\.\d{2}", cols[4]):
            name = cols[0].replace("Google Workspace ", "")
            label = name if cols[1] == "使用情況" else f"{name}（{cols[1]}）"
            items.append(f"{label} ×{cols[3]} = {cols[4]}")
    return items


def parse_statement(text: str, vendor: str, message_id: str) -> Bill:
    num = re.search(r"月結單號碼:\s*(\d+)", text)
    st_date = re.search(r"月結單日期.*?(\d{4}年\d{1,2}月\d{1,2}日)", text, re.S)
    total = re.search(r"總金額 \(([A-Z]{3})\)\s+((?:US)?\$[\d,]+\.\d{2})", text)
    period = re.search(r"(\d{4}年\d{1,2}月\d{1,2}日) - (\d{4}年\d{1,2}月\d{1,2}日)的摘要", text)
    profile = _labeled(text, "帳單編號")
    if not (num and st_date and total and period):
        missing = [n for n, m in [("月結單號碼", num), ("月結單日期", st_date),
                                  ("總金額", total), ("帳單期間", period)] if not m]
        raise ParseError(f"Google 月結單缺少欄位：{', '.join(missing)}")

    start, end = _zh_date(period.group(1)), _zh_date(period.group(2))
    details = _line_items(text)
    tax = re.search(r"(VAT \(\d+%\)|一般銷售稅 \(\d+%\))\s+(?:US)?\$([\d,]+\.\d{2})", text)
    if tax:
        rate = re.search(r"\((\d+)%\)", tax.group(1)).group(1)
        details.append("稅 0%" if rate == "0" else f"VAT {tax.group(2)}")

    if vendor == GCP:
        account = _labeled(text, "帳戶編號") or ""
        description = f"GCP帳戶{account}{T_STATEMENT}"
    else:
        account = _labeled(text, "網域名稱") or ""
        description = f"{account}{T_STATEMENT}"
    if not account:
        raise ParseError("Google 月結單找不到網域名稱／帳戶編號")

    return Bill(
        vendor=vendor,
        doc_type=T_STATEMENT,
        number=num.group(1),
        date=_zh_date(st_date.group(1)),
        currency=total.group(1),
        amount=parse_money(total.group(2)),
        description=description,
        month=start.strftime("%Y-%m"),
        message_id=message_id,
        period=f"{start.isoformat()}~{end.isoformat()}",
        details="；".join(details),
        account=account,
        profile_id=profile or "",
    )
