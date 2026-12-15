"""用記憶體中的假 Drive service 測試 drive.py 的查詢邏輯（不連網路）。"""

import re

import pytest

from src.task_drive_sync.drive import FOLDER_MIME, Drive, DriveError, quote

DOC = "application/vnd.google-apps.document"
FORM = "application/vnd.google-apps.form"


class _Req:
    def __init__(self, result):
        self.result = result

    def execute(self, num_retries=0):
        return self.result


class FakeFiles:
    """只解析 drive.py 會產生的查詢條件；支援分頁。"""

    def __init__(self, files, page_size=2):
        self.files = files
        self.page_size = page_size

    @staticmethod
    def _literal(s):
        return s.replace("\\'", "'").replace("\\\\", "\\")

    def list(self, q, pageToken=None, **_):
        parent = self._literal(re.search(r"'((?:[^'\\]|\\.)*)' in parents", q).group(1))
        name_m = re.search(r"name = '((?:[^'\\]|\\.)*)'", q)
        hits = [
            f
            for f in self.files
            if parent in f["parents"]
            and not f.get("trashed")
            and (not name_m or f["name"] == self._literal(name_m.group(1)))
            and ("mimeType = " not in q or f["mimeType"] == FOLDER_MIME)
        ]
        start = int(pageToken or 0)
        page = hits[start : start + self.page_size]
        resp = {"files": page}
        if start + self.page_size < len(hits):
            resp["nextPageToken"] = str(start + self.page_size)
        return _Req(resp)

    def get(self, fileId, **_):
        return _Req(next(f for f in self.files if f["id"] == fileId))


class FakeService:
    def __init__(self, files):
        self._files = FakeFiles(files)

    def files(self):
        return self._files


def _folder(id, name, parent, **kw):
    return {"id": id, "name": name, "mimeType": FOLDER_MIME, "parents": [parent], **kw}


def _file(id, name, parent, mime="text/plain", size=10, **kw):
    return {"id": id, "name": name, "mimeType": mime, "parents": [parent], "size": str(size), "md5Checksum": "m" + id, **kw}


@pytest.fixture
def drive():
    return Drive(
        FakeService(
            [
                _folder("w", "工作", "root"),
                _folder("b", "B", "w"),
                _folder("q", "it's", "root"),
                _folder("d1", "dup", "root"),
                _folder("d2", "dup", "root"),
                _folder("t", "trashed", "root", trashed=True),
                _file("f1", "a.txt", "b"),
                _folder("sub", "sub", "b"),
                _file("f2", "deep.bin", "sub", size=300),
                {"id": "g1", "name": "報告", "mimeType": DOC, "parents": ["b"]},
                {"id": "g2", "name": "問卷", "mimeType": FORM, "parents": ["b"]},
                _file("x", "gone.txt", "b", trashed=True),
            ]
        )
    )


def test_quote():
    assert quote("it's") == r"'it\'s'"
    assert quote("a\\b") == r"'a\\b'"


def test_resolve_path(drive):
    assert drive.resolve_path("") == "root"
    assert drive.resolve_path("工作/B") == "b"
    assert drive.resolve_path("/工作/B/") == "b"
    assert drive.resolve_path("it's") == "q"


def test_resolve_path_errors(drive):
    with pytest.raises(DriveError, match="找不到資料夾：工作/X"):
        drive.resolve_path("工作/X")
    with pytest.raises(DriveError, match="2 個同名資料夾 dup.*drive_id"):
        drive.resolve_path("dup")
    with pytest.raises(DriveError, match="找不到"):
        drive.resolve_path("trashed")


def test_get_folder(drive):
    assert drive.get_folder("b")["name"] == "B"
    with pytest.raises(DriveError, match="不是資料夾"):
        drive.get_folder("f1")
    with pytest.raises(DriveError, match="垃圾桶"):
        drive.get_folder("t")


def test_walk_paths_and_kinds(drive):
    entries = {e.path: e for e in drive.walk("b")}  # 子項目超過一頁，順便測分頁
    assert set(entries) == {"a.txt", "sub", "sub/deep.bin", "報告", "問卷"}
    assert entries["sub"].is_folder
    assert entries["sub/deep.bin"].size == 300
    assert entries["a.txt"].md5 == "mf1"
    assert entries["報告"].native_kind == "document" and entries["報告"].size is None
    assert entries["問卷"].is_google_native and entries["問卷"].native_kind is None
    assert not entries["a.txt"].is_google_native

