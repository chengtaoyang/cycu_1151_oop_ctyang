"""停止背景執行中的 task_drive_dump（一鍵程式 bin/task_drive_dump_kill.py 的實作）。

用法（在專案根目錄執行）：
  bin/task_drive_dump_kill.py           送 SIGTERM：存好進度、清掉暫存檔再結束，下次執行從中斷處繼續
  bin/task_drive_dump_kill.py --force   等不到結束就強制終止（kill -9）；已下載的檔案仍在，下次會重新比對
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if not p or Path(p).resolve() != _HERE]
sys.path.insert(0, str(_HERE.parents[1]))

from src.task_drive_dump import proc  # noqa: E402
from src.task_drive_dump.config import ConfigError, load  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="停止背景執行中的 task_drive_dump（會存好進度再結束）")
    ap.add_argument("--timeout", type=float, default=60, help="等待程式自己結束的秒數（預設 60）")
    ap.add_argument("--force", action="store_true", help="超過等待時間仍未結束就強制終止（kill -9）")
    ap.add_argument("-c", "--config", type=Path, default=None, help="設定檔（預設 etc/task_drive_dump.yaml）")
    args = ap.parse_args(argv)

    try:
        cfg = load(args.config)
    except ConfigError as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1

    running = proc.read(cfg.local_root)
    if not running:
        print("task_drive_dump 目前沒有在執行。")
        return 0
    pid = running["pid"]
    print(f"停止 task_drive_dump（pid {pid}），等它存好進度…")
    try:
        result = proc.stop(pid, args.timeout, args.force)
    except ProcessLookupError:
        result = "stopped"
    except PermissionError:
        print(f"錯誤：沒有權限停止 pid {pid}（是別的使用者啟動的？）", file=sys.stderr)
        return 1

    if result == "stopped":
        print("已停止。已完成的檔案下次執行不會重新下載。")
    elif result == "killed":
        proc.pid_file(cfg.local_root).unlink(missing_ok=True)
        print("已強制終止。已下載的檔案仍在，下次執行會重新比對（Google 原生檔可能會重新匯出一次）。")
    else:
        print(f"等了 {args.timeout:.0f} 秒仍在執行（可能正在下載大檔案）。可以再等一下，或加 --force 強制終止。")
        return 1
    if running.get("log"):
        print(f"紀錄：{running['log']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
