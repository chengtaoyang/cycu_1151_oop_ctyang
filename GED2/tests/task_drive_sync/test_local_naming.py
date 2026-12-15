import os
import unicodedata
from datetime import datetime

import pytest

from src.task_drive_sync import local
from src.task_drive_sync.naming import (
    conflict_backup_name,
    export_name,
    human_size,
    invalid_local_name,
    is_excluded,
    key,
    labeled_export_name,
    local_name,
    numbered,
)


def test_key_normalizes_unicode_and_case():
    nfd = unicodedata.normalize("NFD", "Café/Ä.txt")
    assert key(nfd) == key("café/ä.TXT")


def test_local_name_and_invalid():
    assert local_name("a/b") == "a／b"
    assert local_name("報告:v2.docx") == "報告:v2.docx"  # macOS 可以用 :
    assert invalid_local_name("..") is not None
    assert invalid_local_name("a／b") is None


def test_numbered():
    assert numbered("a.txt", 2) == "a (2).txt"
    assert numbered(".env", 2) == ".env (2)"
    assert numbered("v1.0", 3, is_dir=True) == "v1.0 (3)"


def test_export_names():
    assert export_name("會議記錄", "docx") == "會議記錄.docx"
    assert export_name("報告.DOCX", "docx") == "報告.DOCX"  # 已經有副檔名就不重複加
    assert export_name("Q1/Q2", "xlsx") == "Q1／Q2.xlsx"
    assert labeled_export_name("報告", "docx", "document") == "報告 (Google 文件).docx"
    assert labeled_export_name("報告.docx", "docx", "document") == "報告 (Google 文件).docx"


def test_is_excluded():
    pats = [".DS_Store", "~$*"]
    assert is_excluded(".DS_Store", pats)
    assert is_excluded("~$報告.docx", pats)
    assert is_excluded(".~gd-abc", pats)  # 內建：下載暫存檔
    assert not is_excluded("報告.docx", pats)


def test_conflict_backup_name():
    when = datetime(2026, 11, 27, 9, 30)
    assert conflict_backup_name("報告.docx", when) == "報告 (雲端備份 2026-11-27 0930).docx"
    assert conflict_backup_name("README", when) == "README (雲端備份 2026-11-27 0930)"
    assert conflict_backup_name(".env", when) == ".env (雲端備份 2026-11-27 0930)"


def test_human_size():
    assert human_size(None) == "-"
    assert human_size(512) == "512 B"
    assert human_size(250 * 1024 * 1024) == "250.0 MB"
    assert human_size(3 * 1024**3) == "3.0 GB"


def test_scan(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.txt").write_text("hi")
    (tmp_path / ".DS_Store").write_text("x")
    (tmp_path / "skipdir").mkdir()
    (tmp_path / "skipdir" / "inner.txt").write_text("x")
    os.symlink(tmp_path / "sub", tmp_path / "link")

    s = local.scan(tmp_path, [".DS_Store", "skipdir"])
    paths = {e.path for e in s.entries.values()}
    assert paths == {"sub", "sub/a.txt"}
    assert s.entries[key("sub/a.txt")].size == 2
    assert ("link", "符號連結不同步") in s.skipped
    # 父資料夾一定排在子項目前面
    assert list(s.entries) == [key("sub"), key("sub/a.txt")]


def test_scan_missing_root(tmp_path):
    assert local.scan(tmp_path / "nope", []).entries == {}


def test_md5_and_time(tmp_path):
    f = tmp_path / "x"
    f.write_bytes(b"")
    assert local.md5_file(f) == "d41d8cd98f00b204e9800998ecf8427e"
    ts = local.rfc3339_to_epoch("2026-11-27T01:33:05.123Z")
    assert local.epoch_to_rfc3339(ts) == "2026-11-27T01:33:05.123Z"


def test_safe_join(tmp_path):
    assert local.safe_join(tmp_path, "a/b") == (tmp_path / "a/b").resolve()
    with pytest.raises(ValueError):
        local.safe_join(tmp_path, "../escape")
