"""列出 Google Drive 的資料夾與檔案，協助填寫 etc/task_drive_sync.yaml。只讀取，不改動任何東西。

用法（在 CTNotebook 根目錄執行）：
  bin/task_drive_sync_list.py                 列出「我的雲端硬碟」第一層的資料夾與 ID
  bin/task_drive_sync_list.py 工作/B          列出指定資料夾的內容
  bin/task_drive_sync_list.py 工作/B -r       遞迴列出所有子資料夾與檔案
  bin/task_drive_sync_list.py --pairs         檢查設定檔中每一組的雲端資料夾，並統計內容
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 以套件方式匯入，避免 config、auth 這類通用模組名稱跟其他套件衝突：
# 移除 bin wrapper 加入的本目錄，改加專案根目錄
_HERE = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if not p or Path(p).resolve() != _HERE]
sys.path.insert(0, str(_HERE.parents[1]))

from src.google_api import ERRORS as GOOGLE_ERRORS, open_drive  # noqa: E402
from src.task_drive_sync.config import ConfigError, load  # noqa: E402
from src.task_drive_sync.drive import Drive, DriveError, RemoteEntry  # noqa: E402
from src.task_drive_sync.naming import human_size  # noqa: E402


def kind_label(e: RemoteEntry) -> str:
    if e.is_folder:
        return "資料夾"
    if e.is_shortcut:
        return "捷徑"
    if e.native_kind:
        return f"Google {e.native_kind}"
    if e.is_google_native:
        return "Google 其他"
    return "檔案"


def print_entries(entries: list[RemoteEntry], show_path: bool) -> None:
    if not entries:
        print("  （空的）")
        return
    for e in entries:
        name = e.path if show_path else e.name
        if e.is_folder:
            name += "/"
        modified = (e.modified_time or "")[:16].replace("T", " ")
        print(f"  {kind_label(e):<18} {human_size(e.size):>9}  {modified:<16}  {e.id}  {name}")


def summarize(entries: list[RemoteEntry], max_size: int) -> str:
    files = [e for e in entries if not e.is_folder]
    folders = len(entries) - len(files)
    normal = [e for e in files if not e.is_google_native and not e.is_shortcut]
    native = [e for e in files if e.native_kind]
    other_native = [e for e in files if e.is_google_native and not e.native_kind]
    shortcuts = [e for e in files if e.is_shortcut]
    too_big = [e for e in normal if (e.size or 0) > max_size]
    total = sum(e.size or 0 for e in normal)

    parts = [f"資料夾 {folders}", f"一般檔案 {len(normal)}（{human_size(total)}）", f"Google 原生（可匯出）{len(native)}"]
    if other_native:
        parts.append(f"Google 原生（無法匯出，將略過）{len(other_native)}")
    if shortcuts:
        parts.append(f"捷徑（將略過）{len(shortcuts)}")
    lines = ["  " + "、".join(parts)]
    if too_big:
        lines.append(f"  超過大小上限（{human_size(max_size)}），將略過：")
        lines += [f"    {e.path}（{human_size(e.size)}）" for e in too_big]
    return "\n".join(lines)


def cmd_pairs(drive: Drive, cfg) -> int:
    failed = 0
    for pair in cfg.pairs:
        print(f"[{pair.name}] 雲端 {pair.drive_label} ↔ 本地 {pair.local}")
        try:
            folder_id = drive.get_folder(pair.drive_id)["id"] if pair.drive_id else drive.resolve_path(pair.drive_path)
            entries = list(drive.walk(folder_id))
        except DriveError as exc:
            print(f"  ✗ {exc}")
            failed += 1
            continue
        if not pair.drive_id:
            print(f"  資料夾 ID：{folder_id}")
        print(summarize(entries, cfg.max_file_size))
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="列出 Google Drive 的資料夾與檔案（唯讀）")
    ap.add_argument("path", nargs="?", default="", help="「我的雲端硬碟」底下的資料夾路徑，例如 工作/B；省略則列出第一層")
    ap.add_argument("-r", "--recursive", action="store_true", help="遞迴列出所有子資料夾與檔案")
    ap.add_argument("--id", help="改用資料夾 ID 指定要列出的資料夾")
    ap.add_argument("--pairs", action="store_true", help="檢查設定檔中每一組的雲端資料夾並統計內容")
    ap.add_argument("-c", "--config", type=Path, default=None, help="設定檔（預設 etc/task_drive_sync.yaml）")
    args = ap.parse_args(argv)

    try:
        cfg = load(args.config)
        drive = open_drive(cfg.account)
        if args.pairs:
            return cmd_pairs(drive, cfg)

        if args.id:
            folder = drive.get_folder(args.id)
            folder_id, label = folder["id"], folder["name"]
        else:
            folder_id = drive.resolve_path(args.path)
            label = args.path.strip("/") or "我的雲端硬碟"
        print(f"{label}（ID {folder_id}）")
        if args.recursive:
            print_entries(list(drive.walk(folder_id)), show_path=True)
        else:
            print_entries(drive.children(folder_id), show_path=False)
        return 0
    except (ConfigError, *GOOGLE_ERRORS, DriveError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
