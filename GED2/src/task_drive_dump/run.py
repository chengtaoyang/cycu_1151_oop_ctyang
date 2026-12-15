"""把指定帳號的 Google Drive 整個下載到本地，以雲端為準覆蓋本地（一鍵程式 bin/task_drive_dump_run.py 的實作）。

用法（在專案根目錄執行，設定讀 etc/task_drive_dump.yaml）：
  bin/task_drive_dump_run.py --dry-run     只列出要做的事，不下載、不改任何檔案（前景）
  bin/task_drive_dump_run.py               在背景下載（同 nohup），記下 pid；已經在執行就只顯示 pid
  bin/task_drive_dump_run.py --prune       另外把「本地有、雲端沒有」的檔案搬到 .trash（不會直接刪除）
  bin/task_drive_dump_run.py --foreground  在前景下載，輸出直接顯示在終端機
  bin/task_drive_dump_kill.py              停止背景下載（會存好進度，下次從中斷處繼續）
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# 以套件方式匯入：移除 bin wrapper 加入的本目錄，改加專案根目錄
_HERE = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if not p or Path(p).resolve() != _HERE]
sys.path.insert(0, str(_HERE.parents[1]))

from src.google_api import ERRORS as GOOGLE_ERRORS, open_drive  # noqa: E402
from src.google_api.drive import DriveError  # noqa: E402
from src.google_api.drive_local import human_size  # noqa: E402
from src.task_drive_dump.config import ConfigError, load  # noqa: E402
from src.task_drive_dump import proc  # noqa: E402
from src.task_drive_dump.dumper import DumpAbort, LockError, Runner, State, lock, plan  # noqa: E402

LIST_LIMIT = 30  # 摘要中每類最多列幾筆


class Logger:
    def __init__(self, path: Path | None):
        self.path = path
        self.fh = None
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.fh = open(path, "a", encoding="utf-8")

    def __call__(self, msg: str) -> None:
        print(msg, flush=True)
        if self.fh:
            self.fh.write(msg + "\n")
            self.fh.flush()


def _list(log, title: str, rows: list[str]) -> None:
    if not rows:
        return
    log(f"{title}（{len(rows)}）：")
    for r in rows[:LIST_LIMIT]:
        log(f"    {r}")
    if len(rows) > LIST_LIMIT:
        log(f"    …還有 {len(rows) - LIST_LIMIT} 筆，完整清單見 logs/")


def dump(drive, cfg, dry_run: bool, prune: bool, log=print) -> int:
    state = State(cfg.local_root / ".state" / f"{cfg.name}.json")
    if cfg.drive_id:
        root_id = drive.get_folder(cfg.drive_id)["id"]
    elif cfg.drive_path:
        root_id = drive.resolve_path(cfg.drive_path)
    else:
        root_id = drive.get_folder("root")["id"]  # 「我的雲端硬碟」根目錄的實際 ID
    if state.root_id and state.root_id != root_id:
        raise DumpAbort(
            f"雲端來源跟上次下載的不是同一個資料夾（上次 ID {state.root_id}，這次 {root_id}）。\n"
            f"確定要改，請換一個 name，或移走 {state.path} 與 {cfg.dump_dir}"
        )

    log(f"帳號 {cfg.account}：{cfg.drive_label} → {cfg.dump_dir}")
    log("讀取雲端檔案清單…")
    entries = list(drive.walk(root_id))
    p = plan(entries, cfg, state)

    counts = {}
    for i in p.items:
        counts[i.kind] = counts.get(i.kind, 0) + 1
    log(
        f"雲端 {len(p.remote_ids)} 個項目：已一致 {p.unchanged + counts.get('adopt', 0)}、"
        f"下載 {counts.get('download', 0)}（{human_size(p.download_bytes)}）、匯出 {counts.get('export', 0)}、"
        f"搬移 {counts.get('move', 0)}、略過 {len(p.skipped)}、本地多出 {len(p.extras)}"
    )
    _list(log, "  用雲端覆蓋本地的修改（本地版本會搬到 .trash）", [f"{i.remote.path}：{i.reason}" for i in p.items if i.backup])
    _list(log, "  略過", [f"{path}：{why}" for path, why in p.skipped])
    _list(log, "  本地有、雲端沒有" + ("（--prune：搬到 .trash）" if prune else "（加 --prune 才會搬到 .trash）"), p.extras)

    if dry_run:
        _list(log, "  將下載／匯出／搬移", [f"{i.remote.path}：{i.reason}" for i in p.items if i.kind != "adopt"])
        log("\n（預覽模式：沒有下載也沒有改動任何檔案）")
        return 0

    state.root_id = root_id
    res = Runner(drive, cfg, state, log).run(p, prune)
    log(
        f"\n完成：下載 {res.done.get('download', 0)}、匯出 {res.done.get('export', 0)}、搬移 {res.done.get('move', 0)}、"
        f"確認一致 {res.done.get('adopt', 0)}"
    )
    _list(log, "  覆蓋前搬到 .trash 的本地版本", res.backed_up)
    _list(log, "  --prune 搬到 .trash", res.pruned)
    _list(log, "  略過", [f"{path}：{why}" for path, why in res.skipped])
    _list(log, "  失敗（下次執行會再試）", [f"{path}：{why}" for path, why in res.failed])
    return 1 if res.failed else 0


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


def _child_argv(args) -> list[str]:
    argv = [sys.executable, str(Path(__file__).resolve()), "--_child"]
    if args.prune:
        argv.append("--prune")
    if args.config:
        argv += ["-c", str(args.config.expanduser().resolve())]
    return argv


def start_background(args, cfg) -> int:
    """在背景啟動（效果同 nohup）：輸出寫到 logs/，關掉終端機或 SSH 斷線都不影響。"""
    running = proc.read(cfg.local_root)
    if running:
        print(f"task_drive_dump 已經在執行中（pid {running['pid']}，{running.get('started', '')} 開始）。")
        if running.get("log"):
            print(f"  看進度：tail -f {running['log']}")
        print("  要停止：bin/task_drive_dump_kill.py")
        return 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = cfg.local_root / "logs" / f"dump_{stamp}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as fh:
        child = subprocess.Popen(
            [*_child_argv(args), "--_log", str(log_path)],
            cwd=Path.cwd(),
            stdin=subprocess.DEVNULL,
            stdout=fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,  # 脫離目前的終端機：SSH 斷線（SIGHUP）不會影響它
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
    # 等一下，確認沒有一啟動就失敗（例如還沒登入、設定錯誤）
    for _ in range(6):
        time.sleep(0.5)
        if child.poll() is not None:
            if child.returncode == 0:
                print("已完成（沒有太多要下載的），紀錄如下：")
            else:
                print(f"背景程序啟動後就結束了（結束碼 {child.returncode}），紀錄如下：")
            print(log_path.read_text(encoding="utf-8").rstrip())
            return child.returncode
    print(f"已在背景開始下載（pid {child.pid}）。")
    print(f"  看進度：tail -f {log_path}")
    print("  要停止：bin/task_drive_dump_kill.py（會存好進度再結束，下次執行從中斷處繼續）")
    return 0


def run_foreground(args, cfg) -> int:
    """實際執行下載。前景執行（--foreground、--dry-run）或背景程序（--_child）都走這裡。"""
    # kill（SIGTERM）與關掉終端機（SIGHUP）都當成 Ctrl-C：存好進度、清掉暫存檔再結束
    signal.signal(signal.SIGTERM, _raise_interrupt)
    signal.signal(signal.SIGHUP, _raise_interrupt)
    with lock(cfg.local_root):
        running = proc.read(cfg.local_root)
        if running and running["pid"] != os.getpid():
            raise LockError(f"task_drive_dump 已經在執行中（pid {running['pid']}）")
        if args.dry_run:
            log = Logger(None)
        elif args._child:
            log = Logger(None)  # 背景程序的 stdout 就是 log 檔
        else:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            log = Logger(cfg.local_root / "logs" / f"dump_{stamp}.log")
        if not args.dry_run:
            proc.write(cfg.local_root, Path(args._log) if args._log else log.path)
        try:
            # 上次被強制終止（kill -9、當機）時留下的下載暫存檔
            shutil.rmtree(cfg.local_root / ".tmp", ignore_errors=True)
            log(f"開始 {datetime.now().isoformat(sep=' ', timespec='seconds')}（pid {os.getpid()}）")
            # 背景程序沒有終端機可以開瀏覽器登入：沒有 token 就直接報錯
            drive = open_drive(cfg.account, interactive=not args._child)
            return dump(drive, cfg, args.dry_run, args.prune, log)
        finally:
            if not args.dry_run:
                proc.remove(cfg.local_root)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="把指定帳號的 Google Drive 整個下載到本地，以雲端為準覆蓋本地。預設在背景執行（同 nohup）。"
    )
    ap.add_argument("--dry-run", action="store_true", help="只列出要做的事，不下載、不改任何檔案（在前景執行）")
    ap.add_argument("--prune", action="store_true", help="把本地有、雲端沒有的檔案搬到 .trash（不會直接刪除）")
    ap.add_argument("--foreground", action="store_true", help="在前景執行，輸出直接顯示在終端機")
    ap.add_argument("-c", "--config", type=Path, default=None, help="設定檔（預設 etc/task_drive_dump.yaml）")
    ap.add_argument("--_child", action="store_true", help=argparse.SUPPRESS)  # 背景程序本身
    ap.add_argument("--_log", default=None, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    try:
        cfg = load(args.config)
        if args.dry_run or args.foreground or args._child:
            return run_foreground(args, cfg)
        return start_background(args, cfg)
    except (ConfigError, *GOOGLE_ERRORS, DriveError, DumpAbort, LockError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已中斷。已完成的檔案下次不會重新下載。", file=sys.stderr, flush=True)
        return 130


if __name__ == "__main__":
    sys.exit(main())
