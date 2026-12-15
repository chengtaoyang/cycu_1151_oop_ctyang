#!/usr/bin/env python3
"""一次性：替既有的台灣連線 JSON 補上 invoice_url（只讀 Gmail 信件，絕不開啟發票連結）。

用法（在專案根目錄）：
  .venv/bin/python src/task_gmail_bills/backfill_invoice_url.py            # 預覽，不寫檔
  .venv/bin/python src/task_gmail_bills/backfill_invoice_url.py --apply    # 實際寫入
"""

import argparse
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bill_organizer import paths  # noqa: E402
from bill_organizer.vendors import ParseError, twconnect  # noqa: E402  先載入 bill_organizer，讓 src.google_api 可以 import
from src.google_api import ERRORS as GOOGLE_ERRORS, open_gmail  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="實際寫入（預設只預覽）")
    ap.add_argument("-c", "--config", type=Path, default=Path.cwd() / "etc" / "task_gmail_bills.yaml")
    args = ap.parse_args()

    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8")) or {}
    out = Path(cfg.get("out") or paths.DEFAULT_OUTPUT).expanduser()
    files = sorted(out.glob("*/台灣連線_*.json"))
    todo = []
    for f in files:
        info = json.loads(f.read_text(encoding="utf-8"))
        if not info.get("invoice_url"):
            todo.append((f, info))
    print(f"找到 {len(files)} 個台灣連線 JSON，其中 {len(todo)} 個缺 invoice_url。")
    if not todo:
        return 0

    try:
        gmail = open_gmail(cfg.get("account"))
    except GOOGLE_ERRORS as e:
        print(f"認證失敗：{e}", file=sys.stderr)
        return 2

    failed = 0
    for f, info in todo:
        try:
            mid = info.get("gmail_message_id")
            if not mid:
                raise ParseError("JSON 沒有 gmail_message_id")
            msg = gmail.get(mid)  # 只讀信件，不開連結
            if twconnect.email_invoice_number(msg) != info["invoice_number"]:
                raise ParseError("信中發票號碼與 JSON 不符")
            url = twconnect.invoice_url(msg)
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"失敗 {f.name}：{e}")
            continue
        print(f"{'寫入' if args.apply else '預覽'} {f.name}\n    {url}")
        if args.apply:
            info["invoice_url"] = url
            f.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    if not args.apply:
        print("\n以上為預覽，加 --apply 才會寫入。")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
