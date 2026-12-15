"""task_drive_dump：用記憶體中的假 Drive 測試整個下載、以雲端覆蓋本地的流程（不連網路）。"""

from pathlib import Path

import pytest

from src.task_drive_dump.config import ConfigError, parse
from src.task_drive_dump.dumper import DumpAbort, State
from src.task_drive_dump.run import dump
from tests.task_drive_sync.fake_drive import ROOT, FakeDrive

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def env(tmp_path):
    cfg = parse({"account": "me", "local_root": str(tmp_path / "dump")}, tmp_path)
    d = FakeDrive()
    logs: list[str] = []

    def run(dry_run=False, prune=False, cfg=cfg):
        d.calls.clear()
        logs.clear()
        return dump(d, cfg, dry_run, prune, logs.append)

    return cfg, d, run, logs


def _tree(root: Path) -> dict[str, bytes | None]:
    return {
        p.relative_to(root).as_posix(): (None if p.is_dir() else p.read_bytes())
        for p in sorted(root.rglob("*"))
    }


def _trash(cfg) -> dict[str, bytes]:
    t = cfg.local_root / ".trash"
    return {"/".join(p.relative_to(t).parts[2:]): p.read_bytes() for p in t.rglob("*") if p.is_file()} if t.exists() else {}


def test_config_defaults(tmp_path):
    cfg = parse({"account": "me"}, tmp_path)
    assert cfg.name == "me"
    assert cfg.dump_dir == (tmp_path / "var/task_drive_dump/me").resolve()
    assert cfg.drive_label == "整個「我的雲端硬碟」"
    assert cfg.max_file_size is None
    with pytest.raises(ConfigError, match="account"):
        parse({}, tmp_path)
    with pytest.raises(ConfigError, match="google_api.yaml"):
        parse({"account": "me", "client_secret": "x"}, tmp_path)


def test_example_config_is_valid():
    from src.task_drive_dump.config import load

    assert load(REPO / "home/users/etc/task_drive_dump.yaml", base=REPO).account


def test_first_dump_then_idle(env):
    cfg, d, run, _ = env
    sub = d.add_folder("工作")
    d.add_file("a.txt", b"A")
    d.add_file("b.txt", b"B", parent=sub)
    d.add_native("會議記錄", parent=sub)
    d.add_folder("空資料夾")

    assert run() == 0
    tree = _tree(cfg.dump_dir)
    assert tree["a.txt"] == b"A"
    assert tree["工作/b.txt"] == b"B"
    assert tree["工作/會議記錄.docx"].startswith("export of 會議記錄".encode())
    assert tree["空資料夾"] is None
    assert State(cfg.local_root / ".state/me.json").root_id == ROOT

    assert run() == 0
    assert d.calls == []  # 第二次什麼都不用做


def test_cloud_change_overwrites_local(env):
    cfg, d, run, _ = env
    fid = d.add_file("a.txt", b"old")
    g = d.add_native("文件")
    run()
    d.edit(fid, b"new")
    d.files[g]["modified"] = "2026-12-02T00:00:00.000Z"
    run()
    assert (cfg.dump_dir / "a.txt").read_bytes() == b"new"
    assert b"2026-12-02" in (cfg.dump_dir / "文件.docx").read_bytes()
    assert _trash(cfg) == {}  # 本地沒改過，不用備份


def test_local_edit_is_overwritten_and_backed_up(env):
    cfg, d, run, logs = env
    d.add_file("a.txt", b"cloud")
    run()
    (cfg.dump_dir / "a.txt").write_bytes(b"my local edit")
    run()
    assert (cfg.dump_dir / "a.txt").read_bytes() == b"cloud"
    assert _trash(cfg) == {"a.txt": b"my local edit"}


def test_existing_identical_local_file_is_adopted_without_download(env):
    cfg, d, run, _ = env
    d.add_file("a.txt", b"same")
    d.add_file("b.txt", b"cloud")
    cfg.dump_dir.mkdir(parents=True)
    (cfg.dump_dir / "a.txt").write_bytes(b"same")
    (cfg.dump_dir / "b.txt").write_bytes(b"different")
    run()
    assert d.calls == ["download b.txt"]
    assert (cfg.dump_dir / "b.txt").read_bytes() == b"cloud"
    assert _trash(cfg) == {"b.txt": b"different"}


def test_cloud_rename_moves_locally_without_download(env):
    cfg, d, run, _ = env
    sub = d.add_folder("新資料夾")
    fid = d.add_file("a.txt", b"A")
    run()
    d.files[fid].update(name="renamed.txt", parent=sub)
    run()
    assert d.calls == []
    tree = _tree(cfg.dump_dir)
    assert tree["新資料夾/renamed.txt"] == b"A"
    assert "a.txt" not in tree


def test_local_only_files_listed_and_pruned_only_with_flag(env):
    cfg, d, run, logs = env
    fid = d.add_file("gone.txt", b"x")
    d.add_file("keep.txt", b"k")
    run()
    d.remove(fid)
    (cfg.dump_dir / "mine").mkdir()
    (cfg.dump_dir / "mine/note.txt").write_bytes(b"n")
    (cfg.dump_dir / ".DS_Store").write_bytes(b"")  # exclude 的不算多餘

    run()
    assert (cfg.dump_dir / "gone.txt").exists()
    assert any("gone.txt" in line for line in logs) and any("mine" in line for line in logs)

    run(prune=True)
    tree = _tree(cfg.dump_dir)
    assert set(tree) == {"keep.txt", ".DS_Store"}
    assert _trash(cfg) == {"gone.txt": b"x", "mine/note.txt": b"n"}


def test_dry_run_changes_nothing(env):
    cfg, d, run, logs = env
    d.add_file("a.txt", b"A")
    assert run(dry_run=True) == 0
    assert d.calls == []
    assert not cfg.local_root.exists() or not (cfg.local_root / ".state").exists()
    assert any("預覽模式" in line for line in logs)


def test_size_limit_and_export_too_large_are_skipped(env, tmp_path):
    cfg, d, run, logs = env
    cfg = parse({"account": "me", "local_root": str(tmp_path / "dump"), "max_file_size_mb": 1}, tmp_path)
    d.add_file("big.bin", b"x" * (1024 * 1024 + 1))
    g = d.add_native("巨大試算表", kind="spreadsheet")
    d.files[g]["too_large"] = True
    d.add_file("ok.txt", b"ok")
    assert run(cfg=cfg) == 0
    assert set(_tree(cfg.dump_dir)) == {"ok.txt"}
    text = "\n".join(logs)
    assert "big.bin" in text and "巨大試算表.xlsx" in text


def test_failed_download_does_not_stop_others(env, monkeypatch):
    cfg, d, run, logs = env
    d.add_file("bad.txt", b"bad")
    d.add_file("good.txt", b"good")
    real = d.download

    def flaky(fid, dest):
        if d.files[fid]["name"] == "bad.txt":
            return "0" * 32  # MD5 不符
        return real(fid, dest)

    monkeypatch.setattr(d, "download", flaky)
    assert run() == 1
    assert set(_tree(cfg.dump_dir)) == {"good.txt"}
    monkeypatch.setattr(d, "download", real)
    assert run() == 0
    assert set(_tree(cfg.dump_dir)) == {"good.txt", "bad.txt"}


def test_abort_when_source_folder_changes(env, tmp_path):
    cfg, d, run, _ = env
    sub = d.add_folder("A")
    run()
    other = parse({"account": "me", "local_root": str(tmp_path / "dump"), "drive_id": sub}, tmp_path)
    with pytest.raises(DumpAbort, match="不是同一個資料夾"):
        run(cfg=other)
