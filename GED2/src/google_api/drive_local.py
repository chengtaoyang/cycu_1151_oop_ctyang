"""Drive → 本地的共用規則（各任務共用）：本地檔名、Google 原生檔的匯出格式、走訪結果整理成本地路徑對照表。

task_drive_sync（雙向同步）與 task_drive_dump（整個 Drive 下載）都用這裡的規則，
所以同一個 Drive 檔案在兩個任務裡會得到一樣的本地名稱。
"""

from __future__ import annotations

import fnmatch
import hashlib
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from .drive import RemoteEntry

CHUNK = 1024 * 1024

# ---- 匯出格式 ---------------------------------------------------------------

DEFAULT_EXPORT = {
    "document": "docx",
    "spreadsheet": "xlsx",
    "presentation": "pptx",
    "drawing": "pdf",
}

# 各類 Google 原生檔可以匯出的格式（副檔名 → MIME type）
_OOXML = "application/vnd.openxmlformats-officedocument"
EXPORT_FORMATS = {
    "document": {
        "docx": f"{_OOXML}.wordprocessingml.document",
        "pdf": "application/pdf",
        "odt": "application/vnd.oasis.opendocument.text",
        "txt": "text/plain",
        "md": "text/markdown",
    },
    "spreadsheet": {
        "xlsx": f"{_OOXML}.spreadsheetml.sheet",
        "pdf": "application/pdf",
        "ods": "application/vnd.oasis.opendocument.spreadsheet",
    },
    "presentation": {
        "pptx": f"{_OOXML}.presentationml.presentation",
        "pdf": "application/pdf",
        "odp": "application/vnd.oasis.opendocument.presentation",
    },
    "drawing": {
        "pdf": "application/pdf",
        "png": "image/png",
        "svg": "image/svg+xml",
        "jpg": "image/jpeg",
    },
}


# ---- 檔名 ---------------------------------------------------------------------

# 下載時的暫存檔放在 local_root/.tmp/，同步資料夾內不會出現暫存檔
INTERNAL_EXCLUDE = [".~gd-*"]


def nfc(s: str) -> str:
    """macOS 可能以 NFD 存檔名，Drive 是 NFC；比對前一律轉成 NFC。"""
    return unicodedata.normalize("NFC", s)


def key(path: str) -> str:
    """比對同一個檔案用的鍵：NFC＋不分大小寫（本地磁碟可能不分大小寫）。"""
    return nfc(path).casefold()


NATIVE_LABEL = {
    "document": "Google 文件",
    "spreadsheet": "Google 試算表",
    "presentation": "Google 簡報",
    "drawing": "Google 繪圖",
}


def local_name(name: str) -> str:
    """Drive 檔名 → 本地檔名：/ 在本地是路徑分隔，換成全形 ／。

    : 在 macOS 的檔案系統可以直接使用（Finder 會顯示成 /），不需轉換。
    已經在 Drive 上的檔案之後都用 file ID 更新，所以雲端上的原名不會被改掉。
    """
    return name.replace("/", "／")


def invalid_local_name(name: str) -> str | None:
    """轉換後仍然無法在本地使用的檔名，回傳原因；可以用就回傳 None。"""
    if name in ("", ".", ".."):
        return "檔名不合法"
    if "\x00" in name:
        return "檔名含有 NUL 字元"
    return None


def _split_ext(name: str) -> tuple[str, str]:
    p = PurePosixPath(name)  # .env 這種開頭是點的檔名，suffix 是空字串
    return (p.stem, p.suffix) if p.suffix else (name, "")


def numbered(name: str, n: int, is_dir: bool = False) -> str:
    """報告.docx → 報告 (2).docx；資料夾不拆副檔名。"""
    stem, suffix = (name, "") if is_dir else _split_ext(name)
    return f"{stem} ({n}){suffix}"


def export_name(name: str, ext: str) -> str:
    """Google 原生檔的本地檔名：會議記錄 → 會議記錄.docx；名稱已經以 .docx 結尾就不重複加。"""
    base = local_name(name)
    return base if base.lower().endswith("." + ext) else f"{base}.{ext}"


def labeled_export_name(name: str, ext: str, kind: str) -> str:
    """跟一般檔案撞名時的匯出檔名：報告 → 報告 (Google 文件).docx"""
    base = export_name(name, ext)[: -len(ext) - 1]
    return f"{base} ({NATIVE_LABEL[kind]}).{ext}"


def is_excluded(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, p) for p in [*patterns, *INTERNAL_EXCLUDE])


def human_size(n: int | None) -> str:
    if n is None:
        return "-"
    size = float(n)
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


# ---- 本地檔案 -----------------------------------------------------------------

def md5_file(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def rfc3339_to_epoch(value: str) -> float:
    """Drive 的 modifiedTime（例如 2026-11-27T01:33:05.123Z）→ epoch 秒數。"""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def epoch_to_rfc3339(ts: float) -> str:
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def safe_join(root: Path, rel: str) -> Path:
    """把相對路徑接到 root 底下，並確認沒有跑出 root（防止 .. 之類的路徑）。"""
    target = (root / rel).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError(f"路徑超出同步資料夾：{rel}")
    return target


# ---- 雲端清單整理 -------------------------------------------------------------

@dataclass
class RemoteScan:
    entries: dict[str, RemoteEntry]  # key(本地路徑) → entry；entry.path 是本地路徑
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (路徑, 原因)
    renamed: list[tuple[str, str]] = field(default_factory=list)  # (本地路徑, 原因)：本地名稱跟 Drive 上不同


def _sort_key(e: RemoteEntry):
    return (e.created_time or "", e.id)


def index(
    entries: list[RemoteEntry],
    exclude: list[str],
    export: dict[str, str] | None = None,
    known: dict[str, str] | None = None,
) -> RemoteScan:
    """把 walk() 的結果整理成以「本地路徑」為鍵的對照表，並決定每個項目在本地的名稱。

    - Drive 檔名中的 / 換成全形 ／。
    - Google 原生檔加上匯出的副檔名（export：類型 → 副檔名）；跟一般檔案撞名時改叫「報告 (Google 文件).docx」。
    - 同一資料夾裡同名（含只差大小寫）的項目，第二個以後加上 (2)、(3)。
      known 是上次同步時的 {file ID: 本地路徑}，已經命名過的項目沿用原本的名稱，所以命名穩定不會跳動。
    - 被排除或有問題的資料夾，底下的所有項目也一併略過（用 parent_id 判斷）。

    entries 必須是父資料夾先出現的順序（walk() 是）。
    """
    export = export or {}
    known = known or {}
    result = RemoteScan({})
    dropped: set[str] = set()
    folder_path: dict[str, str] = {}

    groups: dict[str | None, list[RemoteEntry]] = {}
    for e in entries:
        groups.setdefault(e.parent_id, []).append(e)

    for parent_id, siblings in groups.items():
        if parent_id in dropped:
            dropped.update(e.id for e in siblings)
            continue
        base = folder_path.get(parent_id, "")
        join = (lambda n: f"{base}/{n}") if base else (lambda n: n)

        regular: list[tuple[RemoteEntry, str]] = []
        natives: list[tuple[RemoteEntry, str]] = []
        for e in siblings:
            if is_excluded(e.name, exclude):
                dropped.add(e.id)
                continue
            name = local_name(e.name)
            reason = invalid_local_name(name)
            if reason is None and e.is_shortcut:
                reason = "捷徑不同步"
            elif reason is None and e.is_google_native and not (e.native_kind and e.native_kind in export):
                reason = "這類 Google 原生檔案無法匯出"
            if reason:
                dropped.add(e.id)
                result.skipped.append((join(name), reason))
                continue
            if e.native_kind:
                natives.append((e, export_name(e.name, export[e.native_kind])))
            else:
                regular.append((e, name))

        used: set[str] = set()
        assigned: dict[str, str] = {}

        def take(e: RemoteEntry, name: str) -> None:
            used.add(key(name))
            assigned[e.id] = name

        # 1. 上次同步時已經命名過、而且還在同一個資料夾的，沿用原本的名稱
        for e, _ in sorted(regular + natives, key=lambda x: _sort_key(x[0])):
            prev = known.get(e.id)
            if prev is None:
                continue
            prev_parent, _, prev_name = prev.rpartition("/")
            if key(prev_parent) == key(base) and key(prev_name) not in used:
                take(e, prev_name)

        # 2. 一般檔案與資料夾：依建立時間，先建立的用原名
        for e, want in sorted(regular, key=lambda x: _sort_key(x[0])):
            if e.id in assigned:
                continue
            name, n = want, 2
            while key(name) in used:
                name, n = numbered(want, n, e.is_folder), n + 1
            take(e, name)

        # 3. Google 原生檔：跟一般檔案撞名時加上類型標示，再撞名才編號
        for e, want in sorted(natives, key=lambda x: _sort_key(x[0])):
            if e.id in assigned:
                continue
            ext = export[e.native_kind]
            name = want
            if key(name) in used:
                name = labeled_export_name(e.name, ext, e.native_kind)
            label, n = name, 2
            while key(name) in used:
                name, n = numbered(label, n), n + 1
            take(e, name)

        for e in siblings:
            if e.id not in assigned:
                continue
            name = assigned[e.id]
            path = join(name)
            ext = export[e.native_kind] if e.native_kind else None
            entry = replace(e, path=path, export_ext=ext)
            result.entries[key(path)] = entry
            if e.is_folder:
                folder_path[e.id] = path
            expected = export_name(e.name, ext) if ext else local_name(e.name)
            if name != expected:
                result.renamed.append((path, f"Drive 上的名稱是「{e.name}」，同一資料夾有同名項目"))
            elif name != e.name and not ext:
                result.renamed.append((path, f"Drive 上的名稱是「{e.name}」（/ 在本地換成 ／）"))
    return result


def export_mime(entry: RemoteEntry) -> str:
    return EXPORT_FORMATS[entry.native_kind][entry.export_ext]
