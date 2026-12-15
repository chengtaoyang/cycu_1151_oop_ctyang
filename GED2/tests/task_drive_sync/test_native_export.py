"""Google 原生檔匯出（單向、本地唯讀）：用假 Drive 跑完整同步與刪除流程。"""

import os
import stat

import pytest

from src.task_drive_sync import delete, sync
from src.task_drive_sync.config import load
from src.task_drive_sync.prompt import Prompter

from .fake_drive import ROOT, FakeDrive


@pytest.fixture
def env(tmp_path):
    cfg_path = tmp_path / "gd.yaml"
    cfg_path.write_text(f'account: test\nlocal_root: "{tmp_path / "gd"}"\npairs:\n  - name: T\n    drive_id: "{ROOT}"\n', encoding="utf-8")
    cfg = load(cfg_path)
    return cfg_path, cfg, FakeDrive(), cfg.pairs[0].local


def run(env):
    _, cfg, drive, _ = env
    return sync.sync_pair(drive, cfg, cfg.pairs[0], "both", False)


def calls(drive):
    c, drive.calls = drive.calls, []
    return c


def test_export_read_only_and_refresh(env):
    _, _, drive, loc = env
    gid = drive.add_native("會議記錄")
    sheet = drive.add_native("預算", "spreadsheet")
    assert run(env)
    doc = loc / "會議記錄.docx"
    assert doc.read_bytes().startswith(b"export of \xe6\x9c\x83")  # 「會」
    assert b"wordprocessingml" in doc.read_bytes()
    assert b"spreadsheetml" in (loc / "預算.xlsx").read_bytes()
    assert not os.stat(doc).st_mode & stat.S_IWUSR  # 唯讀
    calls(drive)

    assert run(env) and calls(drive) == []  # 沒變動就不重新匯出

    drive.edit(gid, None, modified="2026-12-05T00:00:00.000Z")
    assert run(env) and calls(drive) == ["export 會議記錄"]
    assert b"2026-12-05" in doc.read_bytes()
    assert run(env) and calls(drive) == []
    assert sheet  # 試算表也有匯出


def test_local_edit_of_export_is_never_uploaded_or_overwritten(env, capsys):
    _, _, drive, loc = env
    gid = drive.add_native("會議記錄")
    run(env)
    doc = loc / "會議記錄.docx"
    os.chmod(doc, 0o644)
    doc.write_bytes(b"my edits")
    drive.edit(gid, None, modified="2026-12-05T00:00:00.000Z")
    calls(drive)
    capsys.readouterr()

    assert run(env)
    assert doc.read_bytes() == b"my edits"
    assert calls(drive) == []
    assert "匯出是單向的" in capsys.readouterr().out


def test_existing_local_file_with_export_name_is_not_overwritten(env, capsys):
    _, _, drive, loc = env
    loc.mkdir(parents=True)
    (loc / "會議記錄.docx").write_bytes(b"local only")
    drive.add_native("會議記錄")
    assert run(env)
    assert (loc / "會議記錄.docx").read_bytes() == b"local only"
    out = capsys.readouterr().out
    assert "不匯出覆蓋" in out
    assert "會議記錄.docx" not in [p for p in drive.tree() if drive.tree()[p] is not None]  # 也沒有被當成一般檔案上傳


def test_export_too_large_is_skipped_not_failed(env, capsys):
    _, _, drive, loc = env
    gid = drive.add_native("巨大的簡報", "presentation")
    drive.files[gid]["too_large"] = True
    assert run(env)  # 不算失敗
    assert not (loc / "巨大的簡報.pptx").exists()
    assert "10 MB" in capsys.readouterr().out


def test_delete_flows_for_natives(env):
    cfg_path, _, drive, loc = env
    keep = drive.add_native("留著")
    drop = drive.add_native("不要了")
    run(env)
    os.chmod(loc / "留著.docx", 0o644)
    (loc / "留著.docx").unlink()  # 本地刪掉匯出檔 → 待處理刪除（刪雲端的 Google 文件）
    os.chmod(loc / "不要了.docx", 0o644)
    (loc / "不要了.docx").unlink()

    answers = iter(["1", "r", "y"])  # 清單依路徑排序：不要了.docx、留著.docx
    order = []

    def ask(prompt):
        order.append(prompt)
        return next(answers)

    delete.main(["-c", str(cfg_path)], prompter=Prompter(ask, out=lambda s: None), drive=drive)
    # 「不要了」選 r → 重新匯出回本地；「留著」選 y → 雲端 Google 文件丟垃圾桶
    assert (loc / "不要了.docx").exists()
    assert keep in drive.trashed and drop in drive.files


def test_remote_native_deleted_then_local_export_edited_is_uploaded(env):
    _, _, drive, loc = env
    gid = drive.add_native("會議記錄")
    run(env)
    drive.remove(gid)
    doc = loc / "會議記錄.docx"
    os.chmod(doc, 0o644)
    doc.write_bytes(b"keep my edits")
    assert run(env)  # 雲端刪了、本地改過 → 保留本地，當成一般檔案上傳
    assert drive.tree()["會議記錄.docx"] == b"keep my edits"
