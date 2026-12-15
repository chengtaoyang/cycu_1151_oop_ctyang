"""檔名規則：廠商_日期_編號_金額_說明.副檔名"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

_BAD = re.compile(r'[/\\:*?"<>|\x00-\x1f]')


def sanitize(part: str) -> str:
    part = _BAD.sub("-", part.strip())
    return re.sub(r"\s+", "", part)


def format_amount(currency: str, amount: Decimal) -> str:
    """USD25.44、TWD29601（整數不帶小數）、不加千分位。"""
    if currency == "USD":
        return f"USD{amount:.2f}"
    if amount == amount.to_integral_value():
        return f"{currency}{int(amount)}"
    return f"{currency}{amount:.2f}"


def build_filename(vendor: str, d: date, number: str, currency: str, amount: Decimal,
                   description: str, ext: str) -> str:
    parts = [
        vendor,
        d.strftime("%Y%m%d"),
        number.replace("-", "") if re.fullmatch(r"[A-Z]{2}-\d{8}", number) else number,
        format_amount(currency, amount),
        description,
    ]
    return "_".join(sanitize(p) for p in parts) + ext


def parse_money(s: str) -> Decimal:
    return Decimal(s.replace(",", "").replace("US$", "").replace("$", "").strip())
