"""刪除程式（delete.py）：用假 Drive 與預先寫好的回答模擬互動。"""

import os

import pytest

from src.task_drive_sync import delete, sync
from src.task_drive_sync.config import load
from src.task_drive_sync.prompt import Prompter

from .fake_drive import ROOT, FakeDrive

T0 = 1_760_000_000


class Answers:
    """依序回答；答完再被問就當成 EOF（使用者按 Ctrl-D）。"""

    def __init__(self, *answers, hook=None):
        self.answers = list(answers)
        self.asked = []
        self.hook = hook

    def __call__(self, prompt):
        self.asked.append(prompt)
        if self.hook:
            self.hook(len(self.asked))
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)


@pytest.fixture
def env(tmp_path):
    cfg_path = tmp_path / "gd.yaml"
    cfg_path.write_text(f'account: test\nlocal_root: "{tmp_path / "gd"}"\npairs:\n  - name: T\n    drive_id: "{ROOT}"\n', encoding="utf-8")
    cfg = load(cfg_path)
    return cfg_path, cfg, FakeDrive(), cfg.pairs[0].local


def write(path, data, t=T0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (t, t))


def do_sync(env):
    _, cfg, drive, _ = env
    assert sync.sync_pair(drive, cfg, cfg.pairs[0], "both", False)


def run_delete(env, *answers, hook=None, dry_run=False):
    cfg_path, _, drive, _ = env
    ans = Answers(*answers, hook=hook)
    argv = ["-c", str(cfg_path)] + (["--dry-run"] if dry_run else [])
    code = delete.main(argv, prompter=Prompter(ans, out=lambda s: None), drive=drive)
    return code, ans


@pytest.fixture
def two_pending(env):
    """cloud.txt 在雲端被刪（候選：刪本地）；local.txt 在本地被刪（候選：刪雲端）。"""
    _, cfg, drive, loc = env
    c = drive.add_file("cloud.txt", b"c")
    drive.add_file("local.txt", b"l")
    do_sync(env)
    drive.remove(c)
    (loc / "local.txt").unlink()
    return env


def pending_after(env, capsys):
    capsys.readouterr()
    do_sync(env)
    return capsys.readouterr().out.count("已刪除")


def test_nothing_pending(env, capsys):
    do_sync(env)
    code, ans = run_delete(env)
    assert code == 0 and ans.asked == []
    assert "沒有需要處理的刪除" in capsys.readouterr().out


def test_dry_run_lists_without_asking(two_pending, capsys):
    _, _, drive, loc = two_pending
    code, ans = run_delete(two_pending, dry_run=True)
    out = capsys.readouterr().out
    assert code == 0 and ans.asked == []
    assert "雲端已刪除 → 刪除本地 cloud.txt" in out and "本地已刪除 → 刪除雲端 local.txt" in out
    assert (loc / "cloud.txt").exists() and "local.txt" in drive.tree()


@pytest.mark.parametrize("answers", [("3",), (), ("2", "no"), ("2",), ("x", "3")])
def test_cancel_paths_delete_nothing(two_pending, answers):
    _, _, drive, loc = two_pending
    run_delete(two_pending, *answers)
    assert (loc / "cloud.txt").exists() and "local.txt" in drive.tree()


def test_delete_all(two_pending, capsys):
    _, cfg, drive, loc = two_pending
    code, _ = run_delete(two_pending, "2", "yes")
    assert code == 0
    assert not (loc / "cloud.txt").exists()
    (trashed,) = list((cfg.local_root / ".trash").rglob("cloud.txt"))
    assert trashed.read_bytes() == b"c" and trashed.parent.name == "T"
    assert "local.txt" not in drive.tree() and drive.calls[-1] == "trash local.txt"
    assert pending_after(two_pending, capsys) == 0  # S 已更新，不再列為待處理
    logs = list((cfg.local_root / "logs").glob("delete_*.log"))
    assert len(logs) == 1 and logs[0].read_text().count("\n") == 2


def test_each_skip_and_restore(two_pending, capsys):
    _, _, drive, loc = two_pending
    # 清單依路徑排序：cloud.txt、local.txt
    run_delete(two_pending, "1", "n", "r")
    assert (loc / "cloud.txt").exists()  # 跳過：保持原狀
    assert (loc / "local.txt").read_bytes() == b"l"  # 還原：從雲端下載回來
    assert pending_after(two_pending, capsys) == 1  # 只剩 cloud.txt


def test_restore_to_cloud(two_pending):
    _, _, drive, loc = two_pending
    run_delete(two_pending, "1", "r", "q")
    assert drive.tree()["cloud.txt"] == b"c"
    assert "local.txt" in drive.tree()  # q：剩下的都跳過


def test_delete_rest_needs_confirmation(two_pending):
    _, _, drive, loc = two_pending
    run_delete(two_pending, "1", "a", "nope", "n", "a", "yes")
    # 第一次 a 沒確認 → 回到同一筆，改答 n；第二筆 a 確認 → 刪
    assert (loc / "cloud.txt").exists()
    assert "local.txt" not in drive.tree()


def test_eof_during_each_means_quit(two_pending):
    _, _, drive, loc = two_pending
    run_delete(two_pending, "1", "y")  # 第二筆時 EOF
    assert not (loc / "cloud.txt").exists()
    assert "local.txt" in drive.tree()


def test_skip_when_local_modified_after_listing(env):
    _, _, drive, loc = env
    c = drive.add_file("a.txt", b"1")
    do_sync(env)
    drive.remove(c)

    def touch(n):
        if n == 2:  # 第 2 個問題（輸入 yes 確認）之前，使用者在本地改了檔案
            write(loc / "a.txt", b"changed", T0 + 50)

    run_delete(env, "2", "yes", hook=touch)
    assert (loc / "a.txt").read_bytes() == b"changed"


def test_skip_when_remote_modified_after_listing(env):
    _, _, drive, loc = env
    fid = drive.add_file("a.txt", b"1")
    do_sync(env)
    (loc / "a.txt").unlink()
    run_delete(env, "2", "yes", hook=lambda n: n == 2 and drive.edit(fid, b"cloud edit"))
    assert drive.tree()["a.txt"] == b"cloud edit"


def test_folder_deleted_with_children(env, capsys):
    _, cfg, drive, loc = env
    x = drive.add_folder("x")
    drive.add_file("a.txt", b"a", parent=x)
    do_sync(env)
    write(loc / "x" / ".DS_Store", b"finder")  # 被排除的檔案不影響刪資料夾
    drive.remove(x)

    run_delete(env, "2", "yes")
    assert not (loc / "x").exists()
    trash = cfg.local_root / ".trash"
    assert len(list(trash.rglob("x/a.txt"))) == 1 and len(list(trash.rglob("x/.DS_Store"))) == 1
    assert pending_after(env, capsys) == 0


def test_folder_kept_when_child_skipped(env):
    _, _, drive, loc = env
    x = drive.add_folder("x")
    drive.add_file("a.txt", b"a", parent=x)
    drive.add_file("b.txt", b"b", parent=x)
    do_sync(env)
    drive.remove(x)
    run_delete(env, "1", "y", "y", "n")  # 清單：x、x/a.txt、x/b.txt
    assert (loc / "x" / "b.txt").exists() and not (loc / "x" / "a.txt").exists()


def test_restore_child_recreates_cloud_folder(env, capsys):
    _, _, drive, loc = env
    x = drive.add_folder("x")
    drive.add_file("a.txt", b"a", parent=x)
    do_sync(env)
    drive.remove(x)
    run_delete(env, "1", "y", "r")  # x：刪本地（但裡面有要還原的檔案 → 保留）；x/a.txt：還原到雲端
    assert drive.tree() == {"x": None, "x/a.txt": b"a"}
    assert (loc / "x" / "a.txt").exists()
    assert pending_after(env, capsys) == 0


def test_remote_folder_delete(env):
    _, _, drive, loc = env
    x = drive.add_folder("x")
    drive.add_file("a.txt", b"a", parent=x)
    do_sync(env)
    for p in [loc / "x" / "a.txt"]:
        p.unlink()
    (loc / "x").rmdir()
    run_delete(env, "2", "yes")
    assert drive.tree() == {}
    assert "trash a.txt" in drive.calls and "trash x" in drive.calls
