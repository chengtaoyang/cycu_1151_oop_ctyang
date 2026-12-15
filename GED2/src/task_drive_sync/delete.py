"""處理「待處理刪除」（一鍵程式 bin/task_drive_sync_delete.py 的實作），規格見 spec.md §5。

用法（在 CTNotebook 根目錄執行）：
  bin/task_drive_sync_delete.py                處理全部組別的待處理刪除
  bin/task_drive_sync_delete.py --only A       只處理 A（可重複指定）
  bin/task_drive_sync_delete.py --dry-run      只列出清單，不詢問也不刪除

刪除一定要經過互動確認，沒有跳過確認的參數。
- 刪雲端：丟進 Drive 垃圾桶（30 天內可救回）。
- 刪本地：搬到 var/task_drive_sync/.trash/<日期時間>/<組名>/<原路徑>。
"""

from __future__ import annotations

import argparse
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

_HERE = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if not p or Path(p).resolve() != _HERE]
sys.path.insert(0, str(_HERE.parents[1]))

from src.google_api import ERRORS as GOOGLE_ERRORS, open_drive  # noqa: E402
from src.task_drive_sync import executor, local, planner, state  # noqa: E402
from src.task_drive_sync.config import Config, ConfigError, load  # noqa: E402
from src.task_drive_sync.drive import DriveError, index  # noqa: E402
from src.task_drive_sync.naming import human_size, key  # noqa: E402
from src.task_drive_sync.prompt import ALL, CANCEL, DELETE, DELETE_REST, QUIT, RESTORE, SKIP, Prompter  # noqa: E402
from src.task_drive_sync.session import LockError, PairAbort, PairSession, lock, prepare  # noqa: E402


@dataclass
class Item:
    ps: PairSession
    pd: planner.PendingDelete

    @property
    def k(self) -> str:
        return key(self.pd.path)

    @property
    def deletes_local(self) -> bool:
        """雲端已刪除 → 要刪的是本地這一份。"""
        return self.pd.deleted_on == "remote"

    def describe(self) -> str:
        if self.deletes_local:
            e = self.ps.scan.entries[self.k]
            size, when = (None if e.is_dir else e.size), datetime.fromtimestamp(e.mtime) if e.mtime else None
            head = "雲端已刪除 → 刪除本地"
        else:
            e = self.ps.remote.entries[self.k]
            size = e.size
            when = datetime.fromtimestamp(local.rfc3339_to_epoch(e.modified_time)) if e.modified_time else None
            head = "本地已刪除 → 刪除雲端"
        info = [x for x in ("資料夾" if self.pd.is_dir else human_size(size), when and when.strftime("%Y-%m-%d %H:%M")) if x]
        slash = "/" if self.pd.is_dir else ""
        return f"[{self.ps.pair.name}] {head} {self.pd.path}{slash}（{'，'.join(info)}）"


def collect(sessions: list[PairSession]) -> list[Item]:
    items = []
    for ps in sessions:
        p = planner.plan(ps.scan, ps.remote, ps.st, ps.cfg.max_file_size, ps.md5)
        items += [Item(ps, pd) for pd in p.pending]
    return items


def decide(items: list[Item], prompter: Prompter) -> list[tuple[Item, str]] | None:
    """詢問使用者；回傳 [(項目, y/n/r)]，取消時回傳 None。"""
    by_pair: dict[str, int] = {}
    for it in items:
        by_pair[it.ps.pair.name] = by_pair.get(it.ps.pair.name, 0) + 1
    summary = f"共 {len(items)} 個項目待刪除（" + "、".join(f"{n}：{c}" for n, c in by_pair.items()) + "）"
    mode = prompter.menu(summary)
    if mode == CANCEL:
        return None
    if mode == ALL:
        return [(it, DELETE) for it in items] if prompter.confirm_all(len(items)) else None

    out: list[tuple[Item, str]] = []
    for i, it in enumerate(items):
        ans = prompter.ask(it.describe())
        if ans == DELETE_REST:
            out += [(x, DELETE) for x in items[i:]]
            break
        if ans == QUIT:
            out += [(x, SKIP) for x in items[i:]]
            break
        out.append((it, ans))
    return out


class Runner:
    """實際執行刪除與還原，並更新 S、寫紀錄檔。"""

    def __init__(self, cfg: Config, log: Callable[[str], None] = print):
        self.cfg = cfg
        self.log = log
        self.stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.logfile = cfg.local_root / "logs" / f"delete_{self.stamp}.log"
        self.counts = {"deleted": 0, "restored": 0, "skipped": 0, "failed": 0, "kept": 0}

    def _record(self, it: Item, action: str, result: str) -> None:
        self.logfile.parent.mkdir(parents=True, exist_ok=True)
        with open(self.logfile, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')}\t{it.ps.pair.name}\t{action}\t{it.pd.path}\t{result}\n")

    # ---- 還原 ----
    def restore(self, ps: PairSession, items: list[Item]) -> None:
        actions: list[planner.Action] = []
        folders = ps.folders()
        planned: set[str] = set()
        for it in sorted(items, key=lambda x: x.pd.path.count("/")):
            p = it.pd.path
            if it.deletes_local:  # 雲端已刪除 → 把本地這份傳回雲端（缺的上層資料夾一併補建）
                parts = p.split("/")
                for n in range(1, len(parts)):
                    anc = "/".join(parts[:n])
                    if key(anc) not in folders and key(anc) not in planned:
                        actions.append(planner.Action(planner.MKDIR_REMOTE, anc, ps.scan.entries[key(anc)]))
                        planned.add(key(anc))
                if it.k not in planned:
                    kind = planner.MKDIR_REMOTE if it.pd.is_dir else planner.UPLOAD
                    actions.append(planner.Action(kind, p, ps.scan.entries[it.k]))
                    planned.add(it.k)
            else:  # 本地已刪除 → 從雲端下載回來
                r = ps.remote.entries[it.k]
                kind = planner.MKDIR_LOCAL if it.pd.is_dir else planner.EXPORT if r.native_kind else planner.DOWNLOAD
                actions.append(planner.Action(kind, p, remote=r))
        if not actions:
            return
        ctx = executor.Context(ps.drive, ps.root_id, ps.pair.local, self.cfg.local_root / ".tmp", ps.st, ps.state_path, folders, ps.md5, self.log)
        res = executor.run(actions, ctx)
        failed = {a.path for a, _ in res.failed}
        for it in items:
            ok = it.pd.path not in failed
            self.counts["restored" if ok else "failed"] += 1
            self._record(it, "還原", "成功" if ok else "失敗")

    # ---- 刪除 ----
    def delete(self, it: Item) -> None:
        ps, p = it.ps, it.pd.path
        try:
            result = self._delete_local(it) if it.deletes_local else self._delete_remote(it)
        except (DriveError, OSError, ValueError) as exc:
            self.counts["failed"] += 1
            self.log(f"  ✗ {p}：{exc}")
            self._record(it, "刪除", f"失敗：{exc}")
            return
        kind, msg = result
        self.counts[kind] += 1
        mark = {"deleted": "✗ 已刪除", "kept": "⚠ 保留", "skipped": "⊘ 跳過"}[kind]
        where = "本地" if it.deletes_local else "雲端"
        self.log(f"  {mark}{where} {p}{'/' if it.pd.is_dir else ''}" + (f"：{msg}" if msg else ""))
        self._record(it, f"刪除{where}", f"{kind} {msg}".strip())
        if kind == "deleted":
            ps.st.forget(it.k)

    def _trash_target(self, it: Item) -> Path:
        return self.cfg.local_root / ".trash" / self.stamp / it.ps.pair.name / it.pd.path

    def _delete_local(self, it: Item) -> tuple[str, str]:
        ps = it.ps
        target = local.safe_join(ps.pair.local, it.pd.path)
        if not target.exists():
            return "deleted", "本地已經不存在"
        if it.pd.is_dir:
            rest = local.scan(target, self.cfg.exclude)
            if rest.entries or rest.skipped:
                return "kept", "資料夾裡還有其他檔案，保留資料夾"
        else:
            e = ps.scan.entries[it.k]
            st = target.stat()
            if (st.st_size, st.st_mtime) != (e.size, e.mtime):
                return "skipped", "本地檔案在列出清單後被修改過，不刪除"
        dest = self._trash_target(it)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if it.pd.is_dir and dest.exists():
            # 子項目剛才已經搬到同一個 .trash 位置：把剩下的（例如被排除的 .DS_Store）併過去再移除空資料夾
            for child in target.iterdir():
                shutil.move(str(child), dest / child.name)
            target.rmdir()
        else:
            shutil.move(str(target), dest)
        return "deleted", f"移到 {dest.relative_to(self.cfg.local_root)}"

    def _delete_remote(self, it: Item) -> tuple[str, str]:
        ps = it.ps
        if local.safe_join(ps.pair.local, it.pd.path).exists():
            return "skipped", "本地在列出清單後又出現同名項目，不刪除"
        r = ps.remote.entries[it.k]
        now = ps.drive.get(r.id)
        if now.get("trashed"):
            return "deleted", "雲端已經在垃圾桶"
        if it.pd.is_dir:
            kids = index(ps.drive.children(r.id), self.cfg.exclude, self.cfg.google_native_export)
            if kids.entries or kids.skipped:
                return "kept", "雲端資料夾裡還有其他檔案，保留資料夾"
        elif r.native_kind:
            if now.get("modifiedTime") != r.modified_time:
                return "skipped", "雲端的 Google 原生檔在列出清單後被修改過，不刪除"
        elif now.get("md5Checksum") != r.md5:
            return "skipped", "雲端檔案在列出清單後被修改過，不刪除"
        ps.drive.trash(r.id)
        what = "Google 原生檔" if r.native_kind else ""
        return "deleted", f"{what}已丟進 Drive 垃圾桶"

    def run(self, decisions: list[tuple[Item, str]]) -> None:
        sessions = {id(it.ps): it.ps for it, _ in decisions}
        try:
            for ps in sessions.values():
                mine = [(it, c) for it, c in decisions if it.ps is ps]
                self.counts["skipped"] += sum(c == SKIP for _, c in mine)
                self.restore(ps, [it for it, c in mine if c == RESTORE])
                dels = [it for it, c in mine if c == DELETE]
                for it in [x for x in dels if not x.pd.is_dir]:
                    self.delete(it)
                for it in sorted([x for x in dels if x.pd.is_dir], key=lambda x: -x.pd.path.count("/")):
                    self.delete(it)
        finally:
            for ps in sessions.values():
                state.save(ps.st, ps.state_path)


def main(argv: list[str] | None = None, prompter: Prompter | None = None, drive=None) -> int:
    ap = argparse.ArgumentParser(description="處理 Google Drive 同步的待處理刪除（一定會詢問）")
    ap.add_argument("--only", action="append", metavar="NAME", help="只處理指定的組別（可重複指定）")
    ap.add_argument("--dry-run", action="store_true", help="只列出清單，不詢問也不刪除")
    ap.add_argument("-c", "--config", type=Path, default=None, help="設定檔（預設 etc/task_drive_sync.yaml）")
    args = ap.parse_args(argv)
    prompter = prompter or Prompter()

    try:
        cfg = load(args.config)
        pairs = cfg.select(args.only)
        with lock(cfg.local_root):
            drive = drive or open_drive(cfg.account)
            sessions, ok = [], True
            for pair in pairs:
                try:
                    sessions.append(prepare(drive, cfg, pair))
                except (DriveError, PairAbort, state.StateError) as exc:
                    print(f"[{pair.name}] ✗ 中止：{exc}")
                    ok = False
            items = collect(sessions)
            if not items:
                print("沒有需要處理的刪除。")
                return 0 if ok else 1
            print("待處理刪除：")
            for it in items:
                print("  " + it.describe())
            if args.dry_run:
                print("（預覽模式：不詢問也不刪除）")
                return 0 if ok else 1
            print()
            decisions = decide(items, prompter)
            if decisions is None:
                print("已取消，沒有刪除任何東西。")
                return 0 if ok else 1
            runner = Runner(cfg)
            runner.run(decisions)
            c = runner.counts
            print(f"\n刪除 {c['deleted']}、還原 {c['restored']}、跳過 {c['skipped']}、保留 {c['kept']}、失敗 {c['failed']}")
            print(f"紀錄檔：{runner.logfile}")
            return 0 if ok and not c["failed"] else 1
    except (ConfigError, *GOOGLE_ERRORS, DriveError, LockError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已中斷。已完成的部分已記錄。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
