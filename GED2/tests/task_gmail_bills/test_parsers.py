from decimal import Decimal

import pytest
from conftest import FIXTURES, SAMPLE_BILLS

from bill_organizer.models import GCP, WORKSPACE
from bill_organizer.naming import build_filename, format_amount, sanitize
from bill_organizer.pdftext import pdf_to_text
from bill_organizer.vendors import aws, github, google, twconnect


def _name(b, ext=".pdf"):
    return build_filename(b.vendor, b.date, b.number, b.currency, b.amount, b.description, ext)


def _sample(prefix):
    files = sorted(SAMPLE_BILLS.glob(prefix + "*.pdf"))
    if not files:
        pytest.skip(f"找不到範例帳單 {prefix}*.pdf")
    return files


# ---- 命名 -------------------------------------------------------------

def test_format_amount():
    assert format_amount("USD", Decimal("25.4")) == "USD25.40"
    assert format_amount("TWD", Decimal("29601.00")) == "TWD29601"
    assert format_amount("TWD", Decimal("10.5")) == "TWD10.50"


def test_sanitize():
    assert sanitize('a/b:c*d?"e<f>g|h') == "a-b-c-d--e-f-g-h"


# ---- 用真實 PDF 驗證：產生的檔名要和手動整理的一模一樣 ------------------

def test_aws_invoice():
    for p in _sample("AWS_"):
        b = aws.parse(pdf_to_text(p.read_bytes()), "m")
        assert _name(b) == p.name
        assert b.month == "2026-10" and b.period == "2026-10-01~2026-10-31"


def test_google_statements():
    checked = 0
    for p in _sample("Google"):
        text = pdf_to_text(p.read_bytes())
        if google.is_gui(text):  # 統一發票不處理，但要能被認出來
            assert "統一發票" in p.name
            continue
        vendor = GCP if p.name.startswith("GoogleCloud") else WORKSPACE
        b = google.parse_statement(text, vendor, "m")
        assert _name(b) == p.name and b.month == "2026-10"
        checked += 1
    assert checked >= 1


def test_google_gui_subjects_are_ignored():
    assert google.is_gui_subject("Google Workspace：隨信附上您的電子應付憑據 (統一發票)")
    assert google.is_gui_subject("Google Workspace: Your electronic invoice (GUI) is attached")
    assert not google.is_gui_subject("Google Workspace：rosa.systems 的應付憑據已開立")


# ---- GitHub -------------------------------------------------------------

GITHUB_EMAIL = """GITHUB RECEIPT - PERSONAL SUBSCRIPTION - chengtaoyang

GitHub Copilot Pro+ - month: $39.00 USD
Nov 6, 2026 - Dec 5, 2026

GitHub Pro - month: $4.00 USD
Nov 6, 2026 - Dec 5, 2026

Total: $43.00 USD*
"""


def test_github_items_from_email():
    items = github.parse_items(GITHUB_EMAIL)
    assert [(i["name"], i["amount"]) for i in items] == [("Copilot Pro+", "39.00"), ("Pro", "4.00")]


def test_github_receipt():
    for p in _sample("GitHub_"):
        b = github.parse(pdf_to_text(p.read_bytes()), GITHUB_EMAIL, "m")
        assert _name(b) == p.name
        assert b.month == "2026-11" and b.period == "2026-11-06~2026-12-05"


# ---- 台灣連線 ------------------------------------------------------------

def test_twconnect_page():
    info = twconnect.parse_page((FIXTURES / "tradevan_sample.html").read_text(encoding="utf-8"))
    assert info["invoice_number"] == "AB12345678"
    assert info["invoice_date"] == "2026-11-01"
    assert info["total"] == "1050" and info["tax"] == "50" and info["currency"] == "TWD"
    assert info["payer_id"] == "@test1234"
    assert info["items"][0]["name"] == "官方帳號（推廣方案：中用量）"
    assert info["transaction_id"] == "9999999"
    b = twconnect.to_bill(info, "m")
    assert _name(b, ".json") == "台灣連線_20261101_AB12345678_TWD1050_LINE官方帳號@test1234.json"
    assert b.month == "2026-11"


def test_twconnect_url_only_allows_tradevan():
    from src.google_api.gmail import Message
    from datetime import datetime

    def msg(html):
        return Message(id="m", received=datetime.now().astimezone(), sender=twconnect.SENDER,
                       subject="台灣連線股份有限公司電子發票開立通知", html=html)

    good = '<a href="https://eci.tradevan.com.tw/APSSIC/receiver/rec002.action?v=x&amp;r=y">發票連結</a>'
    assert twconnect.invoice_url(msg(good)).endswith("?v=x&r=y")
    with pytest.raises(Exception):
        twconnect.invoice_url(msg('<a href="https://evil.example.com/APSSIC/receiver/rec002.action">x</a>'))
