"""依動作清單實際執行，並在每一筆完成後更新同步狀態（S）。

每一筆獨立處理，失敗就記下來繼續做下一筆；失敗的那筆 S 不變，下次同步會重新判斷。
S 每 SAVE_EVERY 筆存檔一次，結束（包括 Ctrl-C）時一定存檔。
"""

from __future__ import annotations

import os
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .drive import DriveError, ExportTooLarge, RemoteEntry, export_mime
from .local import LocalEntry, epoch_to_rfc3339, rfc3339_to_epoch, safe_join
from .local import md5_file
from .naming import conflict_backup_name, key
from .planner import (
    CONFLICT,
    DOWNLOAD,
    EXPORT,
    FORGET,
    MKDIR_LOCAL,
    MKDIR_REMOTE,
    RECORD,
    UPDATE_REMOTE,
    UPLOAD,
    Action,
)
from .state import State, StateEntry, save

EMPTY_MD5 = "d41d8cd98f00b204e9800998ecf8427e"
SAVE_EVERY = 20

SYMBOL = {
    MKDIR_LOCAL: "+ 建立本地資料夾",
    DOWNLOAD: "↓ 下載",
    EXPORT: "⇣ 匯出",
    MKDIR_REMOTE: "+ 建立雲端資料夾",
    UPLOAD: "↑ 上傳",
    UPDATE_REMOTE: "↑ 更新雲端",
    CONFLICT: "⚠ 衝突，以本地為準",
    RECORD: "= 記錄",
    FORGET: "- 移除紀錄",
}


@dataclass
class Context:
    drive: object
    root_id: str
    local_root: Path
    tmp_dir: Path
    state: State
    state_path: Path
    folders: dict[str, str]  # key(雲端資料夾路徑) → ID；"" 是同步根資料夾
    md5: Callable[[str], str]
    log: Callable[[str], None] = print


@dataclass
class Result:
    done: list[Action] = field(default_factory=list)
    failed: list[tuple[Action, str]] = field(default_factory=list)
    backups: list[tuple[str, str]] = field(default_factory=list)  # (原路徑, 雲端備份檔名)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # 執行時才發現要略過的（例如匯出超過上限）


def _split(path: str) -> tuple[str, str]:
    return tuple(path.rsplit("/", 1)) if "/" in path else ("", path)  # type: ignore[return-value]


def _remote_info(r: RemoteEntry | dict) -> dict:
    if isinstance(r, RemoteEntry):
        return {"id": r.id, "size": r.size, "md5": r.md5, "modified_time": r.modified_time}
    size = r.get("size")
    return {"id": r["id"], "size": int(size) if size is not None else None, "md5": r.get("md5Checksum"), "modified_time": r.get("modifiedTime")}


def _local_info(p: Path, md5: str | None) -> dict:
    st = p.stat()
    return {"size": st.st_size, "mtime": st.st_mtime, "md5": md5}


def _same_as_scanned(p: Path, l: LocalEntry | None) -> bool:
    """執行前確認本地檔案跟規劃時一樣（沒有在規劃後被新增或修改）。"""
    if l is None:
        return not p.exists()
    try:
        st = p.stat()
    except FileNotFoundError:
        return False
    return (st.st_size, st.st_mtime) == (l.size, l.mtime)


def _download(ctx: Context, a: Action, dest: Path) -> None:
    r = a.remote
    tmp = ctx.tmp_dir / f".~gd-{uuid.uuid4().hex}"
    try:
        if r.size == 0:
            tmp.write_bytes(b"")
            got = EMPTY_MD5
        else:
            got = ctx.drive.download(r.id, tmp)
        if r.md5 and got != r.md5:
            raise DriveError(f"下載內容的 MD5 不符（預期 {r.md5}，實際 {got}）")
        if r.modified_time:
            t = rfc3339_to_epoch(r.modified_time)
            os.utime(tmp, (t, t))
        if not _same_as_scanned(dest, a.local):
            raise DriveError("本地檔案在規劃後被修改或新增，這次不覆蓋，下次同步再處理")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if tmp.parent.stat().st_dev == dest.parent.stat().st_dev:
            os.replace(tmp, dest)
        else:
            shutil.move(str(tmp), dest)
    finally:
        tmp.unlink(missing_ok=True)


def _export(ctx: Context, a: Action, dest: Path) -> None:
    r = a.remote
    tmp = ctx.tmp_dir / f".~gd-{uuid.uuid4().hex}"
    try:
        ctx.drive.export(r.id, export_mime(r), tmp)
        if r.modified_time:
            t = rfc3339_to_epoch(r.modified_time)
            os.utime(tmp, (t, t))
        os.chmod(tmp, 0o444)  # 唯讀：提醒這是匯出檔，改了也不會上傳
        if not _same_as_scanned(dest, a.local):
            raise DriveError("本地檔案在規劃後被修改或新增，這次不覆蓋，下次同步再處理")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if tmp.parent.stat().st_dev == dest.parent.stat().st_dev:
            os.replace(tmp, dest)
        else:
            shutil.move(str(tmp), dest)
    finally:
        tmp.unlink(missing_ok=True)


def _do(ctx: Context, a: Action, res: Result) -> None:
    k = key(a.path)
    st = ctx.state
    if a.kind == FORGET:
        st.forget(k)
        return

    dest = safe_join(ctx.local_root, a.path)
    parent, name = _split(a.path)

    if a.kind == RECORD:
        if a.local.is_dir:
            st.put(StateEntry(a.path, True, {}, _remote_info(a.remote)))
        else:
            s = st.get(k)
            same = s and s.local and (s.local.get("size"), s.local.get("mtime")) == (a.local.size, a.local.mtime)
            md5 = s.local.get("md5") if same else ctx.md5(a.path)
            local_info = {"size": a.local.size, "mtime": a.local.mtime, "md5": md5}
            st.put(StateEntry(a.path, False, local_info, _remote_info(a.remote), export=bool(a.remote.native_kind)))
        return

    if a.kind == EXPORT:
        _export(ctx, a, dest)
        st.put(StateEntry(a.path, False, _local_info(dest, md5_file(dest)), _remote_info(a.remote), export=True))
        return

    if a.kind == MKDIR_LOCAL:
        dest.mkdir(parents=True, exist_ok=True)
        ctx.folders[k] = a.remote.id
        st.put(StateEntry(a.path, True, {}, _remote_info(a.remote)))
        return

    if a.kind == DOWNLOAD:
        _download(ctx, a, dest)
        st.put(StateEntry(a.path, False, _local_info(dest, a.remote.md5), _remote_info(a.remote)))
        return

    parent_id = ctx.folders.get(key(parent))
    if parent_id is None:
        raise DriveError(f"雲端上層資料夾 {parent} 不存在（可能建立失敗）")

    if a.kind == MKDIR_REMOTE:
        resp = ctx.drive.create_folder(name, parent_id)
        ctx.folders[k] = resp["id"]
        st.put(StateEntry(a.path, True, {}, _remote_info(resp)))
        return

    if a.kind in (UPLOAD, UPDATE_REMOTE, CONFLICT):
        if not _same_as_scanned(dest, a.local):
            raise DriveError("本地檔案在規劃後被修改，這次不上傳，下次同步再處理")
        mtime = epoch_to_rfc3339(a.local.mtime)
        if a.kind == UPLOAD:
            resp = ctx.drive.upload(dest, name=name, parent_id=parent_id, modified_time=mtime)
        else:
            if a.kind == CONFLICT:
                backup = conflict_backup_name(name)
                copied = ctx.drive.copy(a.remote.id, backup)
                bpath = f"{parent}/{backup}" if parent else backup
                st.backups[copied["id"]] = bpath
                res.backups.append((a.path, backup))
            resp = ctx.drive.upload(dest, file_id=a.remote.id, modified_time=mtime)
        local_md5 = ctx.md5(a.path)
        if resp.get("md5Checksum") and resp["md5Checksum"] != local_md5:
            raise DriveError(f"上傳後雲端 MD5 不符（{resp['md5Checksum']}），本地檔案可能在上傳期間被修改")
        st.put(StateEntry(a.path, False, {"size": a.local.size, "mtime": a.local.mtime, "md5": local_md5}, _remote_info(resp)))
        return

    raise ValueError(f"不支援的動作：{a.kind}")


def run(actions: list[Action], ctx: Context) -> Result:
    res = Result()
    ctx.tmp_dir.mkdir(parents=True, exist_ok=True)
    ctx.local_root.mkdir(parents=True, exist_ok=True)
    try:
        for i, a in enumerate(actions, 1):
            try:
                _do(ctx, a, res)
            except ExportTooLarge as exc:
                res.skipped.append((a.path, str(exc)))
                ctx.log(f"  ⊘ {a.path}：{exc}")
                continue
            except (DriveError, OSError, ValueError) as exc:
                res.failed.append((a, str(exc)))
                ctx.log(f"  ✗ {a.path}：{exc}")
                continue
            res.done.append(a)
            if a.kind not in (RECORD, FORGET):
                extra = f"（雲端舊版另存為「{res.backups[-1][1]}」）" if a.kind == CONFLICT else ""
                note = f"（{a.note}）" if a.note and a.kind != CONFLICT else ""
                ctx.log(f"  {SYMBOL[a.kind]} {a.path}{extra}{note}")
            if i % SAVE_EVERY == 0:
                save(ctx.state, ctx.state_path)
    finally:
        save(ctx.state, ctx.state_path)
    return res
