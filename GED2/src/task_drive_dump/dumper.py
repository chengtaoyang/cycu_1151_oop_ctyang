"""把指定帳號的 Drive（或其中一個資料夾）整個下載到本地，以雲端為準覆蓋本地。

規則：
  - 雲端有、本地沒有 → 下載。
  - 雲端內容變了（MD5／修改時間跟上次下載的不同） → 重新下載，覆蓋本地。
  - 本地檔案在上次下載後被改過 → 一樣用雲端覆蓋；被覆蓋的本地版本先搬到 .trash/<時間>/ 保留。
  - 雲端只是改名或搬位置、內容沒變 → 在本地直接搬過去，不重新下載。
  - Google 原生檔（文件、試算表…）依 google_native_export 匯出；超過 Google 10 MB 匯出上限的略過。
  - 本地有、雲端沒有的檔案 → 只列出；加 --prune 才搬到 .trash/<時間>/（不會直接刪除）。

本地結構（local_root 預設 var/task_drive_dump/）：
  <name>/              下載下來的內容
  .state/<name>.json   每個檔案上次下載時的雲端版本與本地大小、時間，用來判斷要不要重新下載
  .trash/<時間>/       被覆蓋或 --prune 移走的本地檔案
  .tmp/                下載中的暫存檔
  logs/                每次執行的紀錄
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from src.google_api.drive import DriveError, ExportTooLarge, RemoteEntry
from src.google_api.drive_local import (
    export_mime,
    human_size,
    index,
    is_excluded,
    key,
    md5_file,
    nfc,
    rfc3339_to_epoch,
    safe_join,
)

from .config import Config

STATE_VERSION = 1
SAVE_EVERY = 50  # 每處理幾個檔案就存一次 state，中斷後下次可以接著做


class DumpAbort(RuntimeError):
    """有安全疑慮，整個停止。"""


class LockError(RuntimeError):
    pass


# ---------------------------------------------------------------- state


class State:
    """{file ID: {path, md5, modified, size, mtime}}：上次下載的雲端版本，以及寫到本地後的大小與修改時間。"""

    def __init__(self, path: Path):
        self.path = path
        self.root_id: str | None = None
        self.files: dict[str, dict] = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("version") != STATE_VERSION:
                    raise ValueError(f"版本 {data.get('version')}")
                self.root_id = data.get("root_id")
                self.files = data.get("files", {})
            except (ValueError, KeyError, AttributeError) as exc:
                raise DumpAbort(f"state 檔損壞：{path}（{exc}）。移走這個檔案後重跑，會重新比對所有檔案") from exc

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        data = {
            "version": STATE_VERSION,
            "root_id": self.root_id,
            "updated": datetime.now().isoformat(timespec="seconds"),
            "files": self.files,
        }
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def record(self, r: RemoteEntry, dest: Path) -> None:
        st = dest.stat()
        self.files[r.id] = {
            "path": r.path,
            "md5": r.md5,
            "modified": r.modified_time,
            "size": st.st_size,
            "mtime": st.st_mtime,
        }


@contextmanager
def lock(local_root: Path):
    """同一個 local_root 同時只允許一個下載程序。"""
    local_root.mkdir(parents=True, exist_ok=True)
    with open(local_root / ".lock", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LockError("另一個 task_drive_dump 程序正在執行，請等它結束再試") from None
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


# ---------------------------------------------------------------- 規劃


@dataclass
class Item:
    kind: str  # download、export、move、adopt（本地已一致，只補記 state）
    remote: RemoteEntry
    reason: str
    move_from: str | None = None  # kind == move 時，本地原本的相對路徑
    backup: bool = False  # 覆蓋前先把本地版本搬到 .trash


@dataclass
class Plan:
    items: list[Item] = field(default_factory=list)
    folders: list[str] = field(default_factory=list)  # 要確保存在的本地資料夾
    unchanged: int = 0
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (路徑, 原因)
    renamed: list[tuple[str, str]] = field(default_factory=list)
    extras: list[str] = field(default_factory=list)  # 本地有、雲端沒有（最上層的那一個）
    remote_ids: set[str] = field(default_factory=set)  # 這次雲端上的所有 file ID

    @property
    def download_bytes(self) -> int:
        return sum(i.remote.size or 0 for i in self.items if i.kind == "download")


def _local_tree(root: Path, exclude: list[str]) -> dict[str, tuple[str, bool]]:
    """{key(相對路徑): (相對路徑, 是否資料夾)}；被 exclude 的不列入（也就不會被當成多餘的）。"""
    out: dict[str, tuple[str, bool]] = {}
    if not root.is_dir():
        return out
    stack = [(root, "")]
    while stack:
        d, rel = stack.pop()
        for p in d.iterdir():
            name = nfc(p.name)
            if is_excluded(name, exclude):
                continue
            r = f"{rel}/{name}" if rel else name
            is_dir = p.is_dir() and not p.is_symlink()
            out[key(r)] = (r, is_dir)
            if is_dir:
                stack.append((p, r))
    return out


def _unchanged_locally(dest: Path, rec: dict) -> bool:
    """本地檔案跟上次寫入時一樣（大小與修改時間）。"""
    try:
        st = dest.stat()
    except FileNotFoundError:
        return False
    return dest.is_file() and st.st_size == rec.get("size") and st.st_mtime == rec.get("mtime")


def plan(entries: list[RemoteEntry], cfg: Config, state: State) -> Plan:
    known = {fid: rec["path"] for fid, rec in state.files.items()}
    scan = index(entries, cfg.exclude, cfg.google_native_export, known)
    result = Plan(skipped=list(scan.skipped), renamed=list(scan.renamed), remote_ids={e.id for e in scan.entries.values()})
    root = cfg.dump_dir
    local = _local_tree(root, cfg.exclude)
    limit = cfg.max_file_size

    for k, r in sorted(scan.entries.items()):
        if r.is_folder:
            result.folders.append(r.path)
            continue
        if limit is not None and not r.native_kind and (r.size or 0) > limit:
            result.skipped.append((r.path, f"超過大小上限（{human_size(r.size)}）"))
            continue
        dest = safe_join(root, r.path)
        rec = state.files.get(r.id)
        same_remote = bool(rec) and rec.get("md5") == r.md5 and rec.get("modified") == r.modified_time
        kind = "export" if r.native_kind else "download"

        if same_remote and rec["path"] == r.path and _unchanged_locally(dest, rec):
            result.unchanged += 1
            continue
        if same_remote and rec["path"] != r.path and not dest.exists():
            old = safe_join(root, rec["path"])
            if _unchanged_locally(old, rec):
                result.items.append(Item("move", r, f"雲端改名或搬移（原本 {rec['path']}）", move_from=rec["path"]))
                continue
        if dest.is_dir():
            result.items.append(Item(kind, r, "本地同名的是資料夾，先搬到 .trash", backup=True))
            continue
        if dest.is_file():
            if not r.native_kind and r.md5 and md5_file(dest) == r.md5:
                result.items.append(Item("adopt", r, "本地內容已經跟雲端一樣"))
            elif rec and same_remote:
                result.items.append(Item(kind, r, "本地被修改過，用雲端覆蓋（本地版本搬到 .trash）", backup=True))
            elif rec:
                result.items.append(Item(kind, r, "雲端有更新", backup=not _unchanged_locally(dest, rec)))
            else:
                result.items.append(Item(kind, r, "本地已有不同內容的檔案，用雲端覆蓋（本地版本搬到 .trash）", backup=True))
            continue
        result.items.append(Item(kind, r, "新檔案"))

    # 本地有、雲端沒有：只列最上層的那一個（資料夾底下的就不重複列）
    # 略過的項目（太大、無法匯出）本地如果有舊檔，也不算多餘
    remote_keys = set(scan.entries) | {key(path) for path, _ in result.skipped}
    moving = {key(i.move_from) for i in result.items if i.move_from}
    for k in sorted(local):
        rel, _ = local[k]
        if k in remote_keys or k in moving:
            continue
        parent = k.rpartition("/")[0]
        if parent and parent not in remote_keys:
            continue  # 上層資料夾已經是多餘的
        result.extras.append(rel)
    return result


# ---------------------------------------------------------------- 執行


@dataclass
class Result:
    done: dict[str, int] = field(default_factory=dict)
    failed: list[tuple[str, str]] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    backed_up: list[str] = field(default_factory=list)
    pruned: list[str] = field(default_factory=list)


class Runner:
    def __init__(self, drive, cfg: Config, state: State, log: Callable[[str], None] = print):
        self.drive, self.cfg, self.state, self.log = drive, cfg, state, log
        self.root = cfg.dump_dir
        self.tmp_dir = cfg.local_root / ".tmp"
        self.trash_dir = cfg.local_root / ".trash" / datetime.now().strftime("%Y%m%d-%H%M%S")

    def _to_trash(self, rel: str) -> None:
        src = safe_join(self.root, rel)
        dst = self.trash_dir / self.cfg.name / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), dst)

    def _fetch(self, item: Item, dest: Path) -> None:
        r = item.remote
        tmp = self.tmp_dir / f".~dump-{uuid.uuid4().hex}"
        try:
            if item.kind == "export":
                self.drive.export(r.id, export_mime(r), tmp)
            elif r.size == 0:
                tmp.write_bytes(b"")
            else:
                got = self.drive.download(r.id, tmp)
                if r.md5 and got != r.md5:
                    raise DriveError(f"下載內容的 MD5 不符（預期 {r.md5}，實際 {got}）")
            if r.modified_time:
                t = rfc3339_to_epoch(r.modified_time)
                os.utime(tmp, (t, t))
            if item.backup and (dest.exists() or dest.is_symlink()):
                self._to_trash(r.path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)

    def _run_items(self, items: list[Item], res: Result) -> None:
        for n, item in enumerate(items, 1):
            r = item.remote
            dest = safe_join(self.root, r.path)
            try:
                if item.kind == "move":
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(safe_join(self.root, item.move_from), dest)
                elif item.kind == "adopt":
                    if r.modified_time:
                        t = rfc3339_to_epoch(r.modified_time)
                        os.utime(dest, (t, t))
                else:
                    self._fetch(item, dest)
                    if item.backup:
                        res.backed_up.append(r.path)
                self.state.record(r, dest)
                res.done[item.kind] = res.done.get(item.kind, 0) + 1
                if item.kind in ("download", "export"):
                    self.log(f"  [{n}/{len(items)}] {'匯出' if item.kind == 'export' else '下載'} {r.path}（{human_size(r.size)}）")
                elif item.kind == "move":
                    self.log(f"  [{n}/{len(items)}] 搬移 {item.move_from} → {r.path}")
            except ExportTooLarge as exc:
                res.skipped.append((r.path, str(exc)))
            except (DriveError, OSError) as exc:
                res.failed.append((r.path, str(exc)))
                self.log(f"  ✗ {r.path}：{exc}")
            if n % SAVE_EVERY == 0:
                self.state.save()

    def run(self, p: Plan, prune: bool) -> Result:
        res = Result()
        self.root.mkdir(parents=True, exist_ok=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

        for rel in p.folders:
            d = safe_join(self.root, rel)
            if d.exists() and not d.is_dir():
                self._to_trash(rel)
                res.backed_up.append(rel)
            d.mkdir(parents=True, exist_ok=True)

        # 先搬移再下載：避免下載的新檔案佔掉要搬過去的位置
        items = sorted(p.items, key=lambda i: i.kind != "move")
        try:
            self._run_items(items, res)
        finally:
            self.state.save()  # 中斷（Ctrl-C）時也保留已完成的部分

        # 雲端已經沒有的檔案，從 state 中移除
        self.state.files = {fid: rec for fid, rec in self.state.files.items() if fid in p.remote_ids}

        if prune:
            for rel in p.extras:
                try:
                    self._to_trash(rel)
                    res.pruned.append(rel)
                except OSError as exc:
                    res.failed.append((rel, f"搬到 .trash 失敗：{exc}"))
        self.state.save()
        return res
