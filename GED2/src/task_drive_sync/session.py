"""同步程式與刪除程式共用的準備工作：加鎖、讀取 S、掃描兩邊、安全檢查。"""

from __future__ import annotations

import fcntl
import functools
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import local, state
from .config import Config, Pair
from .drive import RemoteScan, index
from .local import LocalScan


class LockError(RuntimeError):
    pass


class PairAbort(RuntimeError):
    """這一組有安全疑慮，不處理。"""


@contextmanager
def lock(local_root: Path):
    """同一時間只允許一個同步或刪除程序。"""
    local_root.mkdir(parents=True, exist_ok=True)
    with open(local_root / ".lock", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LockError("另一個 task_drive_sync 同步或刪除程序正在執行，請等它結束再試") from None
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def state_path(cfg: Config, pair: Pair) -> Path:
    return cfg.local_root / ".state" / f"{pair.name}.json"


@dataclass
class PairSession:
    cfg: Config
    pair: Pair
    drive: object
    root_id: str
    remote: RemoteScan
    scan: LocalScan
    st: state.State
    md5: Callable[[str], str]

    @property
    def state_path(self) -> Path:
        return state_path(self.cfg, self.pair)

    def folders(self) -> dict[str, str]:
        f = {k: e.id for k, e in self.remote.entries.items() if e.is_folder}
        f[""] = self.root_id
        return f


def prepare(drive, cfg: Config, pair: Pair) -> PairSession:
    """讀取雲端、本地、S，並做安全檢查；有疑慮就丟 PairAbort。"""
    root_id = drive.get_folder(pair.drive_id)["id"] if pair.drive_id else drive.resolve_path(pair.drive_path)
    st = state.load(state_path(cfg, pair))

    if st.root_id and st.root_id != root_id:
        raise PairAbort(
            f"雲端資料夾跟上次同步的不是同一個（上次 ID {st.root_id}，這次 {root_id}）。"
            f"如果確定要改同步到新資料夾，請先移走 {state_path(cfg, pair)}"
        )
    if st.local and Path(st.local) != pair.local:
        raise PairAbort(f"本地資料夾跟上次同步的不同（上次 {st.local}）。如果確定要改，請先移走 {state_path(cfg, pair)}")
    if st.entries and not pair.local.is_dir():
        raise PairAbort(f"本地資料夾不存在：{pair.local}（上次同步時有 {len(st.entries)} 個項目；不會當成全部被刪除）")

    walked = [e for e in drive.walk(root_id) if e.id not in st.backups]
    remote = index(walked, cfg.exclude, cfg.google_native_export, st.known_paths())
    scan = local.scan(pair.local, cfg.exclude)
    md5 = functools.cache(lambda rel: local.md5_file(local.safe_join(pair.local, rel)))
    st.root_id, st.local = root_id, str(pair.local)
    return PairSession(cfg, pair, drive, root_id, remote, scan, st, md5)
