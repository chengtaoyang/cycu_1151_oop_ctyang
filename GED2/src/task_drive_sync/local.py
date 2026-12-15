"""本地端：掃描同步資料夾、計算 MD5、安全寫入。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from src.google_api.drive_local import epoch_to_rfc3339, md5_file, rfc3339_to_epoch, safe_join  # noqa: F401  重新匯出

from .naming import is_excluded, key, nfc



@dataclass(frozen=True)
class LocalEntry:
    path: str  # 相對於同步資料夾，用 / 分隔，NFC
    is_dir: bool
    size: int = 0
    mtime: float = 0.0


@dataclass
class LocalScan:
    entries: dict[str, LocalEntry]  # key(path) → entry
    skipped: list[tuple[str, str]]  # (路徑, 原因)


def scan(root: Path, exclude: list[str]) -> LocalScan:
    """遞迴掃描 root；排除的資料夾不會往下走，符號連結一律略過。"""
    entries: dict[str, LocalEntry] = {}
    skipped: list[tuple[str, str]] = []
    if not root.is_dir():
        return LocalScan(entries, skipped)

    def visit(dir_path: Path, rel: str) -> None:
        try:
            items = sorted(os.scandir(dir_path), key=lambda d: d.name)
        except OSError as exc:
            skipped.append((rel or ".", f"無法讀取資料夾：{exc.strerror}"))
            return
        for d in items:
            name = nfc(d.name)
            path = f"{rel}/{name}" if rel else name
            if is_excluded(name, exclude):
                continue
            if d.is_symlink():
                skipped.append((path, "符號連結不同步"))
                continue
            k = key(path)
            if k in entries:
                skipped.append((path, f"與 {entries[k].path} 只差大小寫，略過"))
                continue
            if d.is_dir():
                entries[k] = LocalEntry(path, True)
                visit(Path(d.path), path)
            elif d.is_file():
                st = d.stat()
                entries[k] = LocalEntry(path, False, st.st_size, st.st_mtime)
            else:
                skipped.append((path, "不是一般檔案"))

    visit(root, "")
    return LocalScan(entries, skipped)
