"""檔名相關的純函式。通用規則在 src/google_api/drive_local.py，這裡重新匯出並加上同步專用的衝突備份檔名。"""

from __future__ import annotations

from datetime import datetime
from pathlib import PurePosixPath

from src.google_api.drive_local import (  # noqa: F401  重新匯出
    INTERNAL_EXCLUDE,
    NATIVE_LABEL,
    export_name,
    human_size,
    invalid_local_name,
    is_excluded,
    key,
    labeled_export_name,
    local_name,
    nfc,
    numbered,
)


def conflict_backup_name(name: str, when: datetime | None = None) -> str:
    """報告.docx → 報告 (雲端備份 2026-11-27 0930).docx"""
    stamp = (when or datetime.now()).strftime("%Y-%m-%d %H%M")
    p = PurePosixPath(name)
    stem, suffix = (p.stem, p.suffix) if p.stem else (name, "")
    return f"{stem} (雲端備份 {stamp}){suffix}"
