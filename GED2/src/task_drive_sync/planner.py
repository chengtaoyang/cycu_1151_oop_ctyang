"""雙向同步的動作規劃：輸入本地（L）、雲端（R）、上次同步快照（S），輸出動作清單。

純函式：不碰網路，也不讀寫檔案（本地 MD5 由呼叫端提供的函式計算）。
決策規則見 spec.md §4.2；同步程式不刪除任何檔案，刪除只列為「待處理刪除」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .drive import RemoteEntry, RemoteScan
from .local import LocalEntry, LocalScan
from .naming import key
from .state import State, StateEntry

# 雲端 → 本地
MKDIR_LOCAL = "mkdir_local"
DOWNLOAD = "download"
EXPORT = "export"  # Google 原生檔匯出成 Office 格式（單向，本地唯讀）
# 本地 → 雲端
MKDIR_REMOTE = "mkdir_remote"
UPLOAD = "upload"  # 雲端沒有，新建
UPDATE_REMOTE = "update_remote"  # 只有本地改過，覆蓋雲端
CONFLICT = "conflict"  # 兩邊都改過：雲端舊版另存備份，再用本地覆蓋
# 只更新 S，不傳輸
RECORD = "record"
FORGET = "forget"

PULL_KINDS = {MKDIR_LOCAL, DOWNLOAD, EXPORT}
PUSH_KINDS = {MKDIR_REMOTE, UPLOAD, UPDATE_REMOTE, CONFLICT}
TRANSFER_KINDS = PULL_KINDS | PUSH_KINDS


@dataclass(frozen=True)
class Action:
    kind: str
    path: str
    local: LocalEntry | None = None
    remote: RemoteEntry | None = None
    note: str = ""

    @property
    def size(self) -> int | None:
        if self.kind in PULL_KINDS:
            return self.remote.size if self.remote else None
        if self.kind in PUSH_KINDS:
            return self.local.size if self.local and not self.local.is_dir else None
        return None


@dataclass(frozen=True)
class PendingDelete:
    path: str
    deleted_on: str  # "local" 或 "remote"：在哪一邊被刪掉
    is_dir: bool


@dataclass
class Plan:
    actions: list[Action] = field(default_factory=list)
    pending: list[PendingDelete] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    unchanged: int = 0

    def transfers(self) -> list[Action]:
        return [a for a in self.actions if a.kind in TRANSFER_KINDS]

    def only(self, direction: str) -> "Plan":
        """--direction pull／push：只保留該方向的傳輸（RECORD、FORGET 兩個方向都保留）。"""
        drop = PUSH_KINDS if direction == "pull" else PULL_KINDS if direction == "push" else set()
        return Plan([a for a in self.actions if a.kind not in drop], self.pending, self.skipped, self.unchanged)


def _parent(k: str) -> str:
    return k.rsplit("/", 1)[0] if "/" in k else ""


def _depth(path: str) -> int:
    return path.count("/")


def _under(path: str, folder: str) -> bool:
    return key(path).startswith(key(folder) + "/")


def local_changed(l: LocalEntry, s: StateEntry | None, md5: Callable[[str], str]) -> bool:
    if s is None or not s.local:
        return True
    if l.size == s.local.get("size") and l.mtime == s.local.get("mtime"):
        return False
    return md5(l.path) != s.local.get("md5")


def remote_changed(r: RemoteEntry, s: StateEntry | None) -> bool:
    if s is None or not s.remote:
        return True
    return r.md5 != s.remote.get("md5")


def _needs_refresh(l: LocalEntry, r: RemoteEntry, s: StateEntry) -> bool:
    """內容沒變，但 S 記的 mtime、ID 等已過時，需要更新 S（不傳輸）。"""
    sl, sr = s.local or {}, s.remote or {}
    return (l.size, l.mtime) != (sl.get("size"), sl.get("mtime")) or r.id != sr.get("id") or r.modified_time != sr.get("modified_time")


def _plan_export(p: Plan, l: LocalEntry | None, r: RemoteEntry, s: StateEntry | None, md5: Callable[[str], str]) -> None:
    """Google 原生檔：雲端有變動才重新匯出；本地匯出檔被改過就不覆蓋，也不會上傳。"""
    if s is not None and not s.export:
        p.skipped.append((r.path, "上次同步時這裡是一般檔案，現在雲端是 Google 原生檔，略過"))
        return
    remote_moved = s is None or (s.remote or {}).get("modified_time") != r.modified_time
    if l is None:
        if s is None:
            p.actions.append(Action(EXPORT, r.path, remote=r))
        elif remote_moved:
            p.actions.append(Action(EXPORT, r.path, remote=r, note="本地已刪除，但雲端改過，重新匯出"))
        else:
            p.pending.append(PendingDelete(r.path, "local", False))
    elif s is None:
        p.skipped.append((l.path, "本地已有同名檔案，Google 原生檔不匯出覆蓋"))
    elif local_changed(l, s, md5):
        p.skipped.append((l.path, "Google 原生檔的匯出檔在本地被修改過；匯出是單向的，不覆蓋也不上傳"))
    elif remote_moved:
        p.actions.append(Action(EXPORT, l.path, l, r))
    elif (l.size, l.mtime) != ((s.local or {}).get("size"), (s.local or {}).get("mtime")) or r.id != (s.remote or {}).get("id"):
        p.actions.append(Action(RECORD, l.path, l, r))
    else:
        p.unchanged += 1


def plan(L: LocalScan, R: RemoteScan, S: State, max_size: int, md5: Callable[[str], str]) -> Plan:
    p = Plan(skipped=list(L.skipped) + list(R.skipped))
    keys = set(L.entries) | set(R.entries) | set(S.entries)
    blocked: set[str] = set()
    pending_dirs: list[PendingDelete] = []

    for k in sorted(keys, key=lambda k: (k.count("/"), k)):
        if _parent(k) in blocked:
            blocked.add(k)
            continue
        l, r, s = L.entries.get(k), R.entries.get(k), S.get(k)
        path = (l or r or s).path

        types = {t for t in (l.is_dir if l else None, r.is_folder if r else None, s.is_dir if s else None) if t is not None}
        if len(types) > 1:
            p.skipped.append((path, "兩邊（或與上次同步時）的類型不同：一邊是檔案、一邊是資料夾，整個略過"))
            blocked.add(k)
            continue

        if types == {True}:  # ---- 資料夾 ----
            if l and r:
                if s is None or (s.remote or {}).get("id") != r.id:
                    p.actions.append(Action(RECORD, path, l, r))
                else:
                    p.unchanged += 1
            elif l:
                if s is None:
                    p.actions.append(Action(MKDIR_REMOTE, l.path, l))
                else:
                    pending_dirs.append(PendingDelete(l.path, "remote", True))
            elif r:
                if s is None:
                    p.actions.append(Action(MKDIR_LOCAL, r.path, remote=r))
                else:
                    pending_dirs.append(PendingDelete(r.path, "local", True))
            else:
                p.actions.append(Action(FORGET, path))
            continue

        # ---- Google 原生檔：單向匯出 ----
        if r and r.native_kind:
            _plan_export(p, l, r, s, md5)
            continue

        # ---- 檔案 ----
        big = max((l.size if l else 0), (r.size or 0) if r else 0)
        if big > max_size:
            p.skipped.append((path, f"超過大小上限（{big} bytes）"))
            continue
        if r and r.md5 is None:
            p.skipped.append((r.path, "雲端沒有 MD5，無法比對"))
            continue

        if l and r:
            if s is None:
                if l.size == r.size and md5(l.path) == r.md5:
                    p.actions.append(Action(RECORD, l.path, l, r))
                else:
                    p.actions.append(Action(CONFLICT, l.path, l, r, "第一次同步，兩邊內容不同"))
                continue
            lc, rc = local_changed(l, s, md5), remote_changed(r, s)
            if lc and rc:
                if l.size == r.size and md5(l.path) == r.md5:
                    p.actions.append(Action(RECORD, l.path, l, r))
                else:
                    p.actions.append(Action(CONFLICT, l.path, l, r, "兩邊都改過"))
            elif lc:
                p.actions.append(Action(UPDATE_REMOTE, l.path, l, r))
            elif rc:
                p.actions.append(Action(DOWNLOAD, l.path, l, r))
            elif _needs_refresh(l, r, s):
                p.actions.append(Action(RECORD, l.path, l, r))
            else:
                p.unchanged += 1
        elif l:
            if s is None:
                p.actions.append(Action(UPLOAD, l.path, l))
            elif local_changed(l, s, md5):
                p.actions.append(Action(UPLOAD, l.path, l, note="雲端已刪除，但本地改過，重新上傳"))
            else:
                p.pending.append(PendingDelete(l.path, "remote", False))
        elif r:
            if s is None:
                p.actions.append(Action(DOWNLOAD, r.path, remote=r))
            elif remote_changed(r, s):
                p.actions.append(Action(DOWNLOAD, r.path, remote=r, note="本地已刪除，但雲端改過，重新下載"))
            else:
                p.pending.append(PendingDelete(r.path, "local", False))
        else:
            p.actions.append(Action(FORGET, path))

    # 被刪掉的資料夾裡如果還有要傳的東西，就把資料夾補建回來，不列為待刪除（由深到淺處理）
    for d in sorted(pending_dirs, key=lambda d: -_depth(d.path)):
        if any(_under(a.path, d.path) for a in p.actions if a.kind in TRANSFER_KINDS):
            k = key(d.path)
            if d.deleted_on == "remote":
                p.actions.append(Action(MKDIR_REMOTE, d.path, L.entries[k], note="雲端已刪除，但裡面有要上傳的檔案"))
            else:
                p.actions.append(Action(MKDIR_LOCAL, d.path, remote=R.entries[k], note="本地已刪除，但裡面有要下載的檔案"))
        else:
            p.pending.append(d)

    p.actions.sort(key=lambda a: _depth(a.path))  # 穩定排序：上層資料夾一定先建
    p.pending.sort(key=lambda d: d.path)
    return p
