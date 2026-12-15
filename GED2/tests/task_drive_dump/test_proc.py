"""src/task_drive_dump/proc.py：pid 檔的判斷與停止（用一個假的 sleep 程序，不連網路）。"""

import json
import subprocess
import sys

from src.task_drive_dump import proc


def _fake(mark: bool):
    # 命令列含 task_drive_dump 字樣，才會被認成是這個程式
    args = [sys.executable, "-c", "import time; time.sleep(30)"] + (["task_drive_dump"] if mark else [])
    return subprocess.Popen(args)


def test_read_running_and_stop(tmp_path):
    p = _fake(mark=True)
    try:
        proc.pid_file(tmp_path).write_text(json.dumps({"pid": p.pid, "log": "x.log"}))
        assert proc.read(tmp_path)["pid"] == p.pid
        assert proc.stop(p.pid, timeout=5, force=False) == "stopped"
    finally:
        p.kill()
        p.wait()


def test_stale_or_foreign_pid_file_is_cleared(tmp_path):
    p = _fake(mark=False)  # 活著，但不是 task_drive_dump（pid 被重複使用的情況）
    try:
        proc.pid_file(tmp_path).write_text(json.dumps({"pid": p.pid}))
        assert proc.read(tmp_path) is None
        assert not proc.pid_file(tmp_path).exists()
    finally:
        p.kill()
        p.wait()
    proc.pid_file(tmp_path).write_text(json.dumps({"pid": p.pid}))  # 已經結束的程序
    assert proc.read(tmp_path) is None
    proc.pid_file(tmp_path).write_text("壞掉的內容")
    assert proc.read(tmp_path) is None


def test_write_and_remove_only_own(tmp_path):
    proc.write(tmp_path, tmp_path / "a.log")
    assert json.loads(proc.pid_file(tmp_path).read_text())["log"] == str(tmp_path / "a.log")
    proc.remove(tmp_path)
    assert not proc.pid_file(tmp_path).exists()
    proc.pid_file(tmp_path).write_text(json.dumps({"pid": 1}))  # 別人的
    proc.remove(tmp_path)
    assert proc.pid_file(tmp_path).exists()
