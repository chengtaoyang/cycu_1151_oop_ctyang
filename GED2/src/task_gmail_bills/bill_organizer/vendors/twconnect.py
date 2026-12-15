"""台灣連線（LINE 官方帳號）：信中沒有 PDF，從關貿發票頁擷取帳單摘要存成 JSON。"""

from __future__ import annotations

import html as htmllib
import re
from datetime import date
from urllib.parse import urlparse

import requests

from src.google_api.gmail import Message
from ..models import T_EINVOICE, TWCONNECT, Bill
from ..naming import parse_money
from . import Ignore, ParseError

SENDER = "b2ceci@ecimail1.tradevan.com.tw"
ALLOWED_HOST = "eci.tradevan.com.tw"
INVOICE_PATH = "/APSSIC/receiver/rec002.action"


def matches(msg: Message) -> bool:
    return msg.sender == SENDER


def check(msg: Message) -> None:
    # 同一個關貿寄件者也會寄其他公司的發票（例如街口支付）
    if "台灣連線" not in msg.subject:
        raise Ignore(f"非台灣連線的關貿發票：{msg.subject}")


def invoice_url(msg: Message) -> str:
    """從信件 HTML 找出發票連結，只接受關貿網域的發票頁。"""
    for href in re.findall(r'href="([^"]+)"', msg.html):
        url = htmllib.unescape(href)
        u = urlparse(url)
        if u.scheme == "https" and u.hostname == ALLOWED_HOST and u.path == INVOICE_PATH:
            return url
    raise ParseError("信中找不到關貿發票連結")


def email_invoice_number(msg: Message) -> str | None:
    m = re.search(r"發票號碼：\s*([A-Z]{2}\d{8})", msg.html + msg.text)
    return m.group(1) if m else None


def fetch_page(url: str) -> str:
    resp = requests.get(url, timeout=30, headers={"User-Agent": "bill-organizer/0.1"})
    resp.raise_for_status()
    resp.encoding = resp.encoding or "utf-8"
    return resp.text


def page_lines(page_html: str) -> list[str]:
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", page_html)
    s = re.sub(r"(?s)<!--.*?-->", "", s)
    s = re.sub(r"<[^>]+>", "\n", s)
    s = htmllib.unescape(s)
    return [ln.strip() for ln in s.splitlines() if ln.strip()]


_LABELS = {
    "發票號碼", "發票日期", "隨機碼", "會員編號/帳號", "買受人", "買受人統一編號", "開立對象",
    "營業人", "品名", "稅別", "數量", "單價", "金額", "發票總備註", "總計",
    "應稅銷售額", "免稅銷售額", "零稅率銷售額", "營業稅稅額", "發票總金額", "其他資訊",
}


def parse_page(page_html: str) -> dict:
    """頁面後半段（手機版）是「標籤、值」逐行交錯，從最後一個「發票號碼」開始讀。"""
    lines = page_lines(page_html)
    starts = [i for i, ln in enumerate(lines) if ln == "發票號碼"]
    if not starts:
        raise ParseError("關貿頁面找不到發票號碼")
    seq = lines[starts[-1]:]

    fields: dict[str, list[str]] = {}
    for i, ln in enumerate(seq[:-1]):
        nxt = seq[i + 1]
        if ln in _LABELS and nxt not in _LABELS:
            fields.setdefault(ln, []).append(nxt)

    def one(label: str) -> str:
        v = fields.get(label)
        if not v:
            raise ParseError(f"關貿頁面缺少欄位：{label}")
        return v[0]

    seller = next((ln for ln in lines if re.fullmatch(r"\d{8} \S.*", ln)), "")
    currency = next((ln.split(":", 1)[1].strip() for ln in lines if ln.startswith("幣別:")), "TWD")
    txn = next((lines[i + 1] for i, ln in enumerate(lines[:-1]) if ln == "交易編號:"), "")
    note = fields.get("發票總備註", [""])[0]
    payer = re.search(r"Payer ID：\s*(@\w+)", note)

    def nth(label: str, k: int) -> str:
        v = fields.get(label, [])
        return v[k] if k < len(v) else ""

    items = [
        {"name": n, "tax_type": nth("稅別", k), "quantity": nth("數量", k),
         "unit_price": nth("單價", k), "amount": nth("金額", k)}
        for k, n in enumerate(fields.get("品名", []))
    ]

    y, m, d = map(int, one("發票日期").split("/"))
    return {
        "vendor": TWCONNECT,
        "invoice_number": one("發票號碼"),
        "invoice_date": date(y, m, d).isoformat(),
        "random_code": fields.get("隨機碼", [""])[0],
        "seller": {"ban": seller.split(" ", 1)[0] if seller else "",
                   "name": seller.split(" ", 1)[1] if seller else ""},
        "buyer": {"name": fields.get("買受人", [""])[0], "ban": fields.get("買受人統一編號", [""])[0]},
        "member_id": fields.get("會員編號/帳號", [""])[0],
        "items": items,
        "taxable_sales": str(parse_money(fields.get("應稅銷售額", ["0"])[0])),
        "tax": str(parse_money(fields.get("營業稅稅額", ["0"])[0])),
        "total": str(parse_money(one("發票總金額"))),
        "currency": currency,
        "payer_id": payer.group(1) if payer else "",
        "note": note,
        "transaction_id": txn if txn and txn not in _LABELS and not txn.endswith(":") else "",
        "source": "關貿網路電子發票平台",
    }


def to_bill(info: dict, message_id: str) -> Bill:
    d = date.fromisoformat(info["invoice_date"])
    item_names = "、".join(i["name"] for i in info["items"])
    payer = info["payer_id"]
    return Bill(
        vendor=TWCONNECT,
        doc_type=T_EINVOICE,
        number=info["invoice_number"],
        date=d,
        currency=info["currency"],
        amount=parse_money(info["total"]),
        description=f"LINE官方帳號{payer}" if payer else "LINE官方帳號",
        month=d.strftime("%Y-%m"),
        message_id=message_id,
        details=f"{item_names}；稅 {info['tax']}" if item_names else f"稅 {info['tax']}",
        account=payer,
    )
