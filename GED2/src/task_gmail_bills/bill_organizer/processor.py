"""主流程：搜信 → 分類 → 下載／擷取 → 命名存檔 → 更新狀態。"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from src.google_api.gmail import Gmail, Message
from .models import Bill, Failure, RunResult
from .naming import build_filename
from .pdftext import pdf_to_text
from .state import State
from .vendors import Ignore, ParseError, aws, github, google, twconnect

# 只搜尋這些來源；其他信一律不讀
QUERY = (
    '{from:invoicing@aws.com subject:"Amazon Web Services Invoice Available" '
    f"from:{google.SENDER} from:{twconnect.SENDER} "
    'subject:"GitHub Payment Receipt"}'
)


def build_query(since: date) -> str:
    return f"after:{since:%Y/%m/%d} {QUERY}"


def _write_new(path: Path, data: bytes) -> None:
    """不覆寫既有檔案（同名即視為已存在）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(data)


class Processor:
    def __init__(self, gmail: Gmail, state: State, out_root: Path, dry_run: bool = False):
        self.gmail = gmail
        self.state = state
        self.out_root = out_root
        self.dry_run = dry_run

    # ---- 單封信的處理 -------------------------------------------------

    def _save(self, bill: Bill, data: bytes, ext: str, result: RunResult) -> None:
        if bill.key in self.state.bills:
            result.duplicates += 1  # 例如中英文版各寄一次的同一張帳單
            return
        bill.filename = build_filename(bill.vendor, bill.date, bill.number, bill.currency,
                                       bill.amount, bill.description, ext)
        if not self.dry_run:
            _write_new(self.out_root / bill.month / bill.filename, data)
        self.state.add_bill(bill)
        result.new_bills.append(bill)

    def _handle_aws(self, msg: Message, result: RunResult) -> None:
        aws.check(msg)
        for att in msg.pdf_attachments:
            data = self.gmail.attachment_bytes(msg.id, att)
            self._save(aws.parse(pdf_to_text(data), msg.id), data, ".pdf", result)

    def _handle_google(self, msg: Message, result: RunResult) -> None:
        vendor = google.vendor_of(msg)  # 統一發票通知信在這裡就略過，不下載
        statements = 0
        for att in msg.pdf_attachments:
            data = self.gmail.attachment_bytes(msg.id, att)
            text = pdf_to_text(data)
            if google.is_gui(text):
                continue  # 只保留月結單
            self._save(google.parse_statement(text, vendor, msg.id), data, ".pdf", result)
            statements += 1
        if statements == 0:
            raise Ignore("統一發票（只保留月結單）")

    def _handle_twconnect(self, msg: Message, result: RunResult) -> None:
        twconnect.check(msg)
        expected = twconnect.email_invoice_number(msg)
        if expected and any(b.vendor == twconnect.TWCONNECT and b.number == expected
                            for b in self.state.bills.values()):
            result.duplicates += 1
            return
        url = twconnect.invoice_url(msg)
        info = twconnect.parse_page(twconnect.fetch_page(url))
        if expected and info["invoice_number"] != expected:
            raise ParseError(f"關貿頁面的發票號碼 {info['invoice_number']} 與信中 {expected} 不符")
        info["gmail_message_id"] = msg.id
        info["invoice_url"] = url  # 發票下載連結只能下載一次，只記錄、不下載
        bill = twconnect.to_bill(info, msg.id)
        data = json.dumps(info, ensure_ascii=False, indent=2).encode("utf-8")
        self._save(bill, data, ".json", result)

    def _handle_github(self, msg: Message, result: RunResult) -> None:
        github.check(msg)
        for att in msg.pdf_attachments:
            data = self.gmail.attachment_bytes(msg.id, att)
            self._save(github.parse(pdf_to_text(data), msg.text, msg.id), data, ".pdf", result)

    def _handler(self, msg: Message):
        if github.matches(msg):
            return self._handle_github
        if aws.matches(msg):
            return self._handle_aws
        if google.matches(msg):
            return self._handle_google
        if twconnect.matches(msg):
            return self._handle_twconnect
        return None

    # ---- 整批 --------------------------------------------------------

    def run(self, since: date) -> tuple[RunResult, date | None, set[str]]:
        """回傳（結果、這次處理到的最新收信日期、有變動的月份）。"""
        result = RunResult()
        ids = [i for i in self.gmail.search(build_query(since)) if not self.state.is_processed(i)]
        messages = sorted((self.gmail.get(i) for i in ids), key=lambda m: m.received)

        latest: date | None = None
        for msg in messages:
            day = msg.received.date()
            handler = self._handler(msg)
            try:
                if handler is None:
                    raise Ignore("不在處理範圍內的寄件者")
                before = len(result.new_bills)
                handler(msg, result)
                status = "ok" if len(result.new_bills) > before else "duplicate"
                self.state.mark(msg.id, status, day)
            except Ignore as exc:
                result.ignored += 1
                self.state.mark(msg.id, "ignored", day, str(exc))
            except Exception as exc:  # 單封信失敗不中斷，下次執行會再試
                result.failures.append(Failure(msg.id, msg.received.strftime("%Y-%m-%d %H:%M"),
                                               msg.subject, f"{type(exc).__name__}: {exc}"))
                continue
            latest = max(latest, day) if latest else day

        # 有失敗的信時，檢查點不能越過它，否則下次接續就搜不到
        if result.failures and latest:
            first_fail = min(date.fromisoformat(f.received[:10]) for f in result.failures)
            latest = min(latest, first_fail)
        months = {b.month for b in result.new_bills}
        return result, latest, months
