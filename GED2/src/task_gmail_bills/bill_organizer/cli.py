"""命令列介面。

--account 是 etc/google_api.yaml 中的帳號名稱；登入／登出用 bin/google_api_login.py <帳號> gmail。

  python -m bill_organizer --account work run --since 2026-10-12
  python -m bill_organizer run               # 從檢查點接續
  python -m bill_organizer list --since 2026-10-12   # 只連線列出帳單信，不下載、不解析、不改狀態
  python -m bill_organizer report            # 依狀態檔重產所有月份的彙整
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from . import paths
from src.google_api import ERRORS as GOOGLE_ERRORS, open_gmail
from .report import totals, totals_text, write_month
from .state import State


def _date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise argparse.ArgumentTypeError("日期格式須為 YYYY-MM-DD")


def _ask_yes(prompt: str) -> bool:
    if not sys.stdin.isatty():
        return False
    try:
        return input(prompt).strip().lower() in {"y", "yes", "是"}
    except EOFError:
        return False


def _gmail(args):
    return open_gmail(args.account)


def cmd_report(args) -> int:
    state = State(args.state)
    months = sorted({b.month for b in state.bills.values()})
    for m in months:
        write_month(state.bills_in_month(m), m, args.out / m)
        print(f"已產生 {args.out / m / 'bills.html'}")
    if not months:
        print("狀態檔中沒有帳單紀錄。")
    return 0


def cmd_list(args) -> int:
    """連上 Gmail 列出符合的帳單信；不下載附件、不抓網頁、不讀寫檔案與狀態。"""
    from .processor import Processor, build_query

    state = State(args.state)
    since = args.since or state.checkpoint
    if since is None:
        print("請用 --since YYYY-MM-DD 指定從哪天開始找帳單。", file=sys.stderr)
        return 2
    gmail = _gmail(args)
    print(f"連線成功。搜尋 {since.isoformat()} 之後的帳單信…", flush=True)
    proc = Processor(gmail, state, args.out, dry_run=True)
    ids = list(gmail.search(build_query(since)))
    messages = sorted((gmail.get(i) for i in ids), key=lambda m: m.received)

    counts: dict[str, int] = {}
    for m in messages:
        handler = proc._handler(m)
        vendor = handler.__name__.removeprefix("_handle_") if handler else "（未分類）"
        counts[vendor] = counts.get(vendor, 0) + 1
        done = "已處理" if state.is_processed(m.id) else "待處理"
        pdfs = ", ".join(a.filename for a in m.pdf_attachments) or "無 PDF"
        print(f"{m.received:%Y-%m-%d %H:%M}  [{vendor}] {done}  {m.subject}\n    {m.sender}  附件：{pdfs}")
    print(f"\n共 {len(messages)} 封（未下載任何附件）："
          + "、".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return 0


def cmd_run(args) -> int:
    from .processor import Processor

    state = State(args.state)
    since = args.since or state.checkpoint
    if since is None:
        print("第一次執行請用 --since YYYY-MM-DD 指定從哪天開始找帳單。", file=sys.stderr)
        return 2
    gmail = _gmail(args)
    src = "指定日期" if args.since else "檢查點"
    print(f"搜尋 {since.isoformat()} 之後的帳單信（{src}）…", flush=True)

    proc = Processor(gmail, state, args.out, dry_run=args.dry_run)
    result, latest, months = proc.run(since)

    if not args.dry_run:
        for m in sorted(months):
            write_month(state.bills_in_month(m), m, args.out / m)
        state.save()

    # ---- 摘要 ----
    tag = "（試跑，未存檔）" if args.dry_run else ""
    print(f"\n新增 {len(result.new_bills)} 筆{tag}，重複略過 {result.duplicates}，非帳單略過 {result.ignored}。")
    for b in result.new_bills:
        print(f"  {b.month}/{b.filename}")
    if result.new_bills:
        print(f"新增合計：{totals_text(totals(result.new_bills))}")
    if not args.dry_run:
        for m in sorted(months):
            print(f"彙整：{args.out / m / 'bills.html'}、bills.csv")
    if result.failures:
        print(f"\n未處理 {len(result.failures)} 封（下次執行會再試）：")
        for f in result.failures:
            print(f"  {f.received}  {f.subject}\n      → {f.reason}")

    # ---- 檢查點：先問再更新 ----
    if args.dry_run or latest is None:
        return 1 if result.failures else 0
    if state.checkpoint and latest <= state.checkpoint:
        print(f"\n檢查點維持 {state.checkpoint.isoformat()}。")
    elif _ask_yes(f"\n要把檢查點從 {state.checkpoint or '（未設定）'} 更新為 {latest.isoformat()} 嗎？[y/N] "):
        state.checkpoint = latest
        state.save()
        print(f"檢查點已更新為 {latest.isoformat()}。")
    else:
        print(f"檢查點未更新（維持 {state.checkpoint or '未設定'}）。")
    return 1 if result.failures else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="bill_organizer", description="從 Gmail 整理雲端服務帳單")
    p.add_argument("--state", type=Path, default=paths.STATE_FILE, help=f"狀態檔（預設 {paths.STATE_FILE}）")
    p.add_argument("--out", type=Path, default=paths.DEFAULT_OUTPUT, help="輸出根目錄（預設 var/task_gmail_bills/）")
    p.add_argument("--account", help="要用的 Google 帳號：etc/google_api.yaml 中的帳號名稱")
    sub = p.add_subparsers(dest="cmd")

    r = sub.add_parser("run", help="搜尋並整理新帳單（預設指令）")
    r.add_argument("--since", type=_date, help="從這天開始搜尋（YYYY-MM-DD）；不給則用檢查點")
    r.add_argument("--dry-run", action="store_true", help="只列出會產生的檔案，不存檔也不改狀態")
    l = sub.add_parser("list", help="只連線列出符合的帳單信，不下載、不改狀態")
    l.add_argument("--since", type=_date, help="從這天開始搜尋（YYYY-MM-DD）；不給則用檢查點")
    sub.add_parser("report", help="依狀態檔重產所有月份的 bills.html／bills.csv")

    args = p.parse_args(argv)
    if args.cmd is None:  # 沒給指令 = run，從檢查點接續
        args.cmd, args.since, args.dry_run = "run", None, False
    args.out = args.out.expanduser().resolve()
    try:
        return {"run": cmd_run, "list": cmd_list, "report": cmd_report}[args.cmd](args)
    except GOOGLE_ERRORS as exc:
        print(f"認證失敗：{exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已中斷。", file=sys.stderr)
        return 130
