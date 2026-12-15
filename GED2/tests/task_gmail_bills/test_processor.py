"""用假的 Gmail 跑完整流程：分類、去重、配對、分月存檔、彙整、狀態。"""

import json
from datetime import date, datetime, timezone

import pytest
from conftest import FIXTURES, SAMPLE_BILLS

from bill_organizer import report
from src.google_api.gmail import Attachment, Message
from bill_organizer.processor import Processor
from bill_organizer.state import State
from bill_organizer.vendors import twconnect


class FakeGmail:
    def __init__(self, messages, blobs):
        self.messages = {m.id: m for m in messages}
        self.blobs = blobs
        self.queries = []

    def search(self, query):
        self.queries.append(query)
        return list(self.messages)

    def get(self, mid):
        return self.messages[mid]

    def attachment_bytes(self, mid, att):
        return self.blobs[att.attachment_id]


def _when(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).astimezone()


def _pdf(name):
    p = next(iter(SAMPLE_BILLS.glob(name)), None)
    if p is None:
        pytest.skip(f"找不到範例帳單 {name}")
    return p.read_bytes()


@pytest.fixture
def mailbox():
    blobs = {
        "aws": _pdf("AWS_*.pdf"),
        "st_hodala": _pdf("GoogleWorkspace_*_5723188708_*.pdf"),
        "gui_hodala": _pdf("GoogleWorkspace_*_GL22304638_*.pdf"),
        "gcp": _pdf("GoogleCloud_*.pdf"),
        "github": _pdf("GitHub_*.pdf"),
    }
    pdf = lambda key: [Attachment(f"{key}.pdf", "application/pdf", key)]  # noqa: E731
    msgs = [
        Message("m-gui", _when("2026-11-02T10:07:07"), "payments-noreply@google.com",
                "Google Workspace：隨信附上您的電子應付憑據 (統一發票)", text="客戶號碼 3735-3735-5086",
                attachments=pdf("gui_hodala")),
        Message("m-aws", _when("2026-11-20T03:33:58"), "me@gmail.com",
                "Fwd: Amazon Web Services Invoice Available [Invoice ID: 2885765613]", attachments=pdf("aws")),
        Message("m-st-zh", _when("2026-11-02T09:43:38"), "payments-noreply@google.com",
                "Google Workspace：hodala.rosa.systems 的應付憑據已開立", attachments=pdf("st_hodala")),
        Message("m-st-en", _when("2026-11-02T09:43:38"), "payments-noreply@google.com",
                "Google Workspace: Your invoice is available for hodala.rosa.systems", attachments=pdf("st_hodala")),
        Message("m-gcp", _when("2026-11-02T05:49:51"), "payments-noreply@google.com",
                "Google Cloud Platform & APIs：0129CF-1B8ECE-06F300 的應付憑據已開立", attachments=pdf("gcp")),
        Message("m-yt", _when("2026-11-05T00:00:00"), "payments-noreply@google.com",
                "YouTube：隨信附上您的電子應付憑據(統一發票)", attachments=pdf("gcp")),
        Message("m-gh", _when("2026-11-06T18:55:36"), "me@gmail.com",
                "Fwd: [GitHub] Payment Receipt for chengtaoyang",
                text="GitHub Copilot Pro+ - month: $39.00 USD\nNov 6, 2026 - Dec 5, 2026\n",
                attachments=pdf("github")),
        Message("m-tw", _when("2026-10-31T17:42:52"), twconnect.SENDER, "台灣連線股份有限公司電子發票開立通知",
                html='發票號碼：AB12345678<br><a href="https://eci.tradevan.com.tw/APSSIC/receiver/rec002.action?v=1&amp;r=2">發票連結</a>'),
        Message("m-tw-bad", _when("2026-11-10T02:35:27"), twconnect.SENDER, "台灣連線股份有限公司電子發票開立通知",
                html="發票號碼：HH00000000（沒有連結）"),
    ]
    return FakeGmail(msgs, blobs)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    page = (FIXTURES / "tradevan_sample.html").read_text(encoding="utf-8")
    monkeypatch.setattr(twconnect, "fetch_page", lambda url: page)


def test_full_run(tmp_path, mailbox):
    state = State(tmp_path / "state.json")
    out = tmp_path / "Bills"
    result, latest, months = Processor(mailbox, state, out).run(date(2026, 10, 12))

    assert "after:2026/10/12" in mailbox.queries[0]
    names = sorted(f"{b.month}/{b.filename}" for b in result.new_bills)
    assert names == [
        "2026-10/AWS_20261101_2885765613_USD25.44_帳戶522227377554_10月月結單.pdf",
        "2026-10/GoogleCloud_20261031_5740331609_TWD29601_GCP帳戶0129CF-1B8ECE-06F300月結單.pdf",
        "2026-10/GoogleWorkspace_20261031_5723188708_USD109.37_hodala.rosa.systems月結單.pdf",
        "2026-11/GitHub_20261106_ch_3UYsGbJFr6CCHwIi0JydPUB6_USD43.00_chengtaoyang訂閱.pdf",
        "2026-11/台灣連線_20261101_AB12345678_TWD1050_LINE官方帳號@test1234.json",
    ]
    for n in names:
        assert (out / n).exists()
    tw = json.loads((out / "2026-11/台灣連線_20261101_AB12345678_TWD1050_LINE官方帳號@test1234.json").read_text(encoding="utf-8"))
    assert tw["invoice_url"] == "https://eci.tradevan.com.tw/APSSIC/receiver/rec002.action?v=1&r=2"
    assert result.duplicates == 1  # 英文版月結單
    assert result.ignored == 2  # 統一發票、YouTube
    assert [f.message_id for f in result.failures] == ["m-tw-bad"]
    # 失敗的信在 11/10，檢查點不得越過它
    assert latest == date(2026, 11, 10)
    assert not state.is_processed("m-tw-bad")

    # 彙整
    for m in months:
        report.write_month(state.bills_in_month(m), m, out / m)
    oct_totals = report.totals(state.bills_in_month("2026-10"))
    assert str(oct_totals["USD"]) == "134.81" and int(oct_totals["TWD"]) == 29601
    csv_text = (out / "2026-10" / "bills.csv").read_bytes()
    assert csv_text.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM，Excel 開啟不亂碼
    html = (out / "2026-10" / "bills.html").read_text(encoding="utf-8")
    assert "GL-22304638" not in html
    assert '<span class="val">134.81</span>' in html and '<span class="val">29,601</span>' in html
    assert 'data-f="gws"' in html  # 廠商篩選按鈕

    # 再跑一次：不重複下載
    state.save()
    state2 = State(tmp_path / "state.json")
    result2, _, _ = Processor(mailbox, state2, out).run(date(2026, 10, 12))
    assert result2.new_bills == []
    assert [f.message_id for f in result2.failures] == ["m-tw-bad"]


def test_dry_run_writes_nothing(tmp_path, mailbox):
    state = State(tmp_path / "state.json")
    result, _, _ = Processor(mailbox, state, tmp_path / "Bills", dry_run=True).run(date(2026, 10, 12))
    assert result.new_bills
    assert not (tmp_path / "Bills").exists()
