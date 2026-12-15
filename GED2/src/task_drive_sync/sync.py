"""Google Drive 雙向同步（一鍵程式 bin/task_drive_sync_run.py 的實作）。

用法（在 CTNotebook 根目錄執行）：
  bin/task_drive_sync_run.py                       同步全部組別（雙向）
  bin/task_drive_sync_run.py --only CTNotebook     只同步指定的組別（可重複指定）
  bin/task_drive_sync_run.py --dry-run             只列出將要做的動作
  bin/task_drive_sync_run.py --direction pull      這次只做雲端 → 本地（push：只做本地 → 雲端）

同步程式不刪除任何檔案；在其中一邊被刪除的檔案會列為「待處理刪除」，
由 bin/task_drive_sync_delete.py 詢問後處理。
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

_HERE = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if not p or Path(p).resolve() != _HERE]
sys.path.insert(0, str(_HERE.parents[1]))

from src.google_api import ERRORS as GOOGLE_ERRORS, open_drive  # noqa: E402
from src.task_drive_sync import executor, planner, state  # noqa: E402
from src.task_drive_sync.config import Config, ConfigError, Pair, load  # noqa: E402
from src.task_drive_sync.drive import Drive, DriveError  # noqa: E402
from src.task_drive_sync.session import LockError, PairAbort, lock, prepare  # noqa: E402
from src.task_drive_sync.naming import human_size  # noqa: E402


def describe(a: planner.Action) -> str:
    size = f"（{human_size(a.size)}）" if a.size is not None else ""
    note = f"：{a.note}" if a.note else ""
    if a.kind == planner.CONFLICT:
        note += "；雲端舊版會先另存備份"
    return f"  {executor.SYMBOL[a.kind]} {a.path}{size}{note}"


def sync_pair(drive: Drive, cfg: Config, pair: Pair, direction: str, dry_run: bool, log: Callable[[str], None] = print) -> bool:
    """同步一組；回傳是否全部成功。"""
    arrow = {"both": "⇄", "pull": "←", "push": "→"}[direction]
    log(f"\n[{pair.name}] 本地 {pair.local} {arrow} 雲端 {pair.drive_label}")
    try:
        ps = prepare(drive, cfg, pair)
    except (DriveError, PairAbort, state.StateError) as exc:
        log(f"  ✗ 中止：{exc}")
        return False

    plan = planner.plan(ps.scan, ps.remote, ps.st, cfg.max_file_size, ps.md5).only(direction)
    transfers = plan.transfers()
    counts: dict[str, int] = {}
    for a in transfers:
        counts[a.kind] = counts.get(a.kind, 0) + 1
    total = sum(a.size or 0 for a in transfers)
    parts = [f"{executor.SYMBOL[k]} {n}" for k, n in counts.items()] or ["無需傳輸"]
    log(f"  {'、'.join(parts)}（{human_size(total)}）；已一致 {plan.unchanged}，略過 {len(plan.skipped)}，待處理刪除 {len(plan.pending)}")

    ok = True
    skipped = list(plan.skipped)
    if dry_run:
        for a in transfers:
            log(describe(a))
    elif plan.actions:
        ctx = executor.Context(drive, ps.root_id, pair.local, cfg.local_root / ".tmp", ps.st, ps.state_path, ps.folders(), ps.md5, log)
        res = executor.run(plan.actions, ctx)
        skipped += res.skipped
        if transfers or res.failed:
            log(f"  完成 {sum(a.kind in planner.TRANSFER_KINDS for a in res.done)} 項，失敗 {len(res.failed)} 項")
        if res.backups:
            log("  衝突（以本地為準，雲端舊版另存備份，不會下載到本地）：")
            for path, backup in res.backups:
                log(f"    ⚠ {path} → 雲端舊版：{backup}")
        ok = not res.failed
    else:
        state.save(ps.st, ps.state_path)

    if ps.remote.renamed:
        log("  本地名稱跟 Drive 不同：")
        for path, reason in ps.remote.renamed:
            log(f"    ≠ {path}：{reason}")
    if skipped:
        log("  略過：")
        for path, reason in skipped:
            log(f"    ⊘ {path}：{reason}")
    if plan.pending:
        log("  待處理刪除（同步程式不會刪除，也不會補回）：")
        for d in plan.pending:
            where = "本地" if d.deleted_on == "local" else "雲端"
            log(f"    ✗ {d.path}{'/' if d.is_dir else ''}：{where}已刪除")
        log(f"  有 {len(plan.pending)} 個項目在其中一邊被刪除，請執行 bin/task_drive_sync_delete.py 處理")
    return ok


class SyncLog:
    """同時印到終端機並寫進 var/task_drive_sync/logs/sync_<時間>.log。"""

    def __init__(self, path: Path | None):
        self.path = path
        self._fh = None
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._fh = open(path, "a", encoding="utf-8")

    def __call__(self, line: str) -> None:
        print(line)
        if self._fh:
            self._fh.write(line + "\n")
            self._fh.flush()

    def close(self) -> None:
        if self._fh:
            self._fh.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Google Drive 雙向同步")
    ap.add_argument("--direction", choices=["both", "pull", "push"], default="both", help="pull：只做雲端→本地；push：只做本地→雲端；預設雙向")
    ap.add_argument("--only", action="append", metavar="NAME", help="只同步指定的組別（可重複指定）")
    ap.add_argument("--dry-run", action="store_true", help="只列出將要做的動作，不傳輸也不更新同步狀態")
    ap.add_argument("-c", "--config", type=Path, default=None, help="設定檔（預設 etc/task_drive_sync.yaml）")
    args = ap.parse_args(argv)

    try:
        cfg = load(args.config)
        pairs = cfg.select(args.only)
        with lock(cfg.local_root):
            drive = open_drive(cfg.account)
            if args.dry_run:
                print("（預覽模式：不會傳輸任何檔案，也不會更新同步狀態）")
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            log = SyncLog(None if args.dry_run else cfg.local_root / "logs" / f"sync_{stamp}.log")
            try:
                log(f"同步開始 {datetime.now():%Y-%m-%d %H:%M:%S}（方向：{args.direction}）")
                results = [sync_pair(drive, cfg, p, args.direction, args.dry_run, log) for p in pairs]
            finally:
                log.close()
            if log.path:
                print(f"\n紀錄檔：{log.path}")
    except (ConfigError, *GOOGLE_ERRORS, DriveError, LockError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已中斷。已完成的部分已記錄，下次執行會接著處理剩下的。", file=sys.stderr)
        return 130
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
