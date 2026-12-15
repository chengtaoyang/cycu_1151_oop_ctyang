"""背景執行的 pid 檔管理：記錄、檢查是否仍在執行、停止。

pid 檔：<local_root>/run.pid（預設 var/task_drive_dump/run.pid），內容是 JSON：
  {"pid": 12345, "log": "…/logs/dump_20261205-220000.log", "started": "2026-12-05T22:00:00"}
由背景程序自己在取得鎖之後寫入、結束時刪除；程序被 kill -9 等方式終止而留下的舊 pid 檔，
下次檢查時發現該 pid 已經不是 task_drive_dump 就自動清掉。
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from datetime import datetime
from pathlib import Path

PID_NAME = "run.pid"
MARK = "task_drive_dump"  # 用來確認 pid 真的是這個程式，而不是剛好被重複使用的 pid


def pid_file(local_root: Path) -> Path:
    return local_root / PID_NAME


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # 存在，只是不是我們的程序
    # 已經結束但還沒被回收的程序（zombie）也算已經停止
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", "stat="], capture_output=True, text=True, timeout=5)
        return not out.stdout.strip().startswith("Z")
    except (OSError, subprocess.SubprocessError):
        return True


def _command(pid: int) -> str:
    """程序的命令列；macOS 沒有 /proc，所以用 ps（Linux 與 macOS 都有）。"""
    try:
        out = subprocess.run(["ps", "-ww", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=5)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def read(local_root: Path) -> dict | None:
    """仍在執行就回傳 pid 檔內容；沒有、或是舊的（程序已不在）就回傳 None，並清掉舊 pid 檔。"""
    path = pid_file(local_root)
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
        pid = int(info["pid"])
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError):
        path.unlink(missing_ok=True)
        return None
    if _alive(pid) and MARK in _command(pid):
        return info
    path.unlink(missing_ok=True)
    return None


def write(local_root: Path, log: Path | None) -> None:
    local_root.mkdir(parents=True, exist_ok=True)
    info = {"pid": os.getpid(), "log": str(log) if log else None, "started": datetime.now().isoformat(timespec="seconds")}
    tmp = pid_file(local_root).with_suffix(".tmp")
    tmp.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, pid_file(local_root))


def remove(local_root: Path) -> None:
    """只刪自己的 pid 檔（避免刪到別的程序剛寫入的）。"""
    path = pid_file(local_root)
    try:
        if int(json.loads(path.read_text(encoding="utf-8"))["pid"]) == os.getpid():
            path.unlink()
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pass


def stop(pid: int, timeout: float, force: bool) -> str:
    """送 SIGTERM（程式會存好進度再結束），等到結束為止；回傳結果說明。"""
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _alive(pid):
            return "stopped"
        time.sleep(0.5)
    if force:
        os.kill(pid, signal.SIGKILL)
        time.sleep(0.5)
        return "killed" if not _alive(pid) else "still-running"
    return "still-running"
