"""用假 Drive 跑完整的雙向同步（sync_pair），連續多次執行，驗證決策表與安全機制。"""

import json
import os

import pytest

from src.task_drive_sync import sync
from src.task_drive_sync.config import parse

from .fake_drive import ROOT, FakeDrive

T0 = 1_760_000_000  # 固定的本地 mtime，避免同一秒內修改分不出來


@pytest.fixture
def env(tmp_path):
    cfg = parse(
        {"account": "test", "local_root": str(tmp_path / "gd"), "max_file_size_mb": 1, "pairs": [{"name": "T", "drive_id": ROOT}]},
        tmp_path,
    )
    drive = FakeDrive()
    return cfg, drive, cfg.pairs[0].local


def run(env, direction="both", dry_run=False):
    cfg, drive, _ = env
    return sync.sync_pair(drive, cfg, cfg.pairs[0], direction, dry_run)


def write(path, data, t=T0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (t, t))


def local_tree(root):
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = None if p.is_dir() else p.read_bytes()
    return out


def transfers(drive):
    calls, drive.calls = drive.calls, []
    return calls


def test_first_sync_merges_both_sides_then_idle(env, capsys):
    cfg, drive, loc = env
    sub = drive.add_folder("雲端資料夾")
    drive.add_file("r.txt", b"remote", parent=sub)
    drive.add_file("same.txt", b"same")
    write(loc / "本地資料夾" / "l.txt", b"local")
    write(loc / "same.txt", b"same")

    assert run(env)
    assert local_tree(loc) == drive.tree()
    assert set(drive.tree()) == {"雲端資料夾", "雲端資料夾/r.txt", "same.txt", "本地資料夾", "本地資料夾/l.txt"}
    transfers(drive)

    assert run(env)
    assert transfers(drive) == []
    assert "無需傳輸" in capsys.readouterr().out
    st = json.loads((cfg.local_root / ".state" / "T.json").read_text())
    assert st["root_id"] == ROOT and "本地資料夾/l.txt" in st["entries"]


def test_edits_flow_both_ways(env):
    _, drive, loc = env
    fid = drive.add_file("a.txt", b"v1")
    write(loc / "b.txt", b"v1")
    run(env)

    write(loc / "b.txt", b"local v2", T0 + 10)
    drive.edit(fid, b"remote v2")
    transfers(drive)
    assert run(env)
    assert (loc / "a.txt").read_bytes() == b"remote v2"
    assert drive.tree()["b.txt"] == b"local v2"
    assert sorted(transfers(drive)) == ["download a.txt", "update b.txt"]
    assert run(env) and transfers(drive) == []


def test_conflict_local_wins_and_backup_stays_in_cloud(env):
    _, drive, loc = env
    fid = drive.add_file("報告.txt", b"base")
    run(env)
    write(loc / "報告.txt", b"local edit", T0 + 10)
    drive.edit(fid, b"cloud edit")

    assert run(env)
    tree = drive.tree()
    (backup,) = [p for p in tree if "雲端備份" in p]
    assert tree["報告.txt"] == b"local edit" and tree[backup] == b"cloud edit"
    assert local_tree(loc) == {"報告.txt": b"local edit"}  # 備份不下載
    transfers(drive)
    assert run(env) and transfers(drive) == []  # 下次同步也不會下載備份


def test_deletions_are_never_propagated(env, capsys):
    _, drive, loc = env
    gone_remote = drive.add_file("cloud-deleted.txt", b"x")
    drive.add_file("local-deleted.txt", b"y")
    run(env)
    drive.remove(gone_remote)
    (loc / "local-deleted.txt").unlink()
    capsys.readouterr()

    for _ in range(2):  # 連續兩次都一樣：不刪、不補
        assert run(env)
        assert (loc / "cloud-deleted.txt").exists()
        assert "local-deleted.txt" in drive.tree()
        assert not (loc / "local-deleted.txt").exists()
        assert "cloud-deleted.txt" not in drive.tree()
    out = capsys.readouterr().out
    assert "cloud-deleted.txt：雲端已刪除" in out and "local-deleted.txt：本地已刪除" in out
    assert "bin/task_drive_sync_delete.py" in out


def test_modified_beats_deleted(env):
    _, drive, loc = env
    fid = drive.add_file("keep-remote.txt", b"1")
    drive.add_file("keep-local.txt", b"2")
    run(env)
    (loc / "keep-remote.txt").unlink()
    drive.edit(fid, b"1 edited")
    drive.remove(drive.find("keep-local.txt"))
    write(loc / "keep-local.txt", b"2 edited", T0 + 10)

    assert run(env)
    assert (loc / "keep-remote.txt").read_bytes() == b"1 edited"
    assert drive.tree()["keep-local.txt"] == b"2 edited"


def test_direction_and_dry_run(env):
    cfg, drive, loc = env
    drive.add_file("down.txt", b"d")
    write(loc / "up.txt", b"u")

    run(env, dry_run=True)
    assert not (loc / "down.txt").exists() and "up.txt" not in drive.tree()
    assert not (cfg.local_root / ".state" / "T.json").exists()

    run(env, direction="pull")
    assert (loc / "down.txt").exists() and "up.txt" not in drive.tree()
    run(env, direction="push")
    assert drive.tree()["up.txt"] == b"u"


def test_local_edit_during_sync_is_not_overwritten(env, monkeypatch):
    _, drive, loc = env
    fid = drive.add_file("a.txt", b"v1")
    run(env)
    drive.edit(fid, b"cloud v2")
    real = drive.download

    def racing_download(file_id, dest):
        write(loc / "a.txt", b"edited while downloading", T0 + 99)
        return real(file_id, dest)

    monkeypatch.setattr(drive, "download", racing_download)
    assert not run(env)  # 這一筆失敗
    assert (loc / "a.txt").read_bytes() == b"edited while downloading"
    monkeypatch.setattr(drive, "download", real)
    assert run(env)  # 下次同步：兩邊都改過 → 衝突，以本地為準
    tree = drive.tree()
    assert tree["a.txt"] == b"edited while downloading"
    assert any("雲端備份" in p for p in tree)


def test_abort_when_local_folder_missing(env, capsys):
    _, drive, loc = env
    drive.add_file("a.txt", b"1")
    run(env)
    for p in sorted(loc.rglob("*"), reverse=True):
        p.unlink()
    loc.rmdir()
    assert not run(env)
    assert "本地資料夾不存在" in capsys.readouterr().out
    assert "a.txt" in drive.tree()


def test_abort_when_remote_root_changes(env, capsys):
    cfg, drive, _ = env
    run(env)
    other = drive.add_folder("other")
    pair = cfg.pairs[0].__class__(name="T", local=cfg.pairs[0].local, drive_id=other)
    assert not sync.sync_pair(drive, cfg, pair, "both", False)
    assert "不是同一個" in capsys.readouterr().out


def test_over_size_limit_skipped(env, capsys):
    _, drive, loc = env
    drive.add_file("huge.bin", b"x" * (1024 * 1024 + 1))
    write(loc / "huge-local.bin", b"y" * (1024 * 1024 + 1))
    assert run(env)
    assert not (loc / "huge.bin").exists() and "huge-local.bin" not in drive.tree()
    assert capsys.readouterr().out.count("超過大小上限") == 2
