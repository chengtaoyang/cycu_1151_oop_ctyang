"""drive.index() 的本地命名規則：同名編號、/ 轉換、Google 原生檔匯出檔名、命名穩定。"""

from src.task_drive_sync.config import DEFAULT_EXPORT
from src.task_drive_sync.drive import index

from .fake_drive import FakeDrive

SHORTCUT = "application/vnd.google-apps.shortcut"
FORM = "application/vnd.google-apps.form"


def paths(scan):
    return {e.path: e.id for e in scan.entries.values()}


def test_duplicates_get_numbers_by_creation_order():
    d = FakeDrive()
    first = d.add_file("a.txt", b"1")
    second = d.add_file("a.txt", b"2")
    third = d.add_file("A.TXT", b"3")  # 只差大小寫也算同名
    scan = index(list(d.walk()), [])
    assert paths(scan) == {"a.txt": first, "a (2).txt": second, "A (3).TXT": third}
    assert {p for p, _ in scan.renamed} == {"a (2).txt", "A (3).TXT"}


def test_duplicate_folders_keep_children_apart():
    d = FakeDrive()
    x1, x2 = d.add_folder("X"), d.add_folder("X")
    d.add_file("in.txt", b"1", parent=x1)
    d.add_file("in.txt", b"2", parent=x2)
    scan = index(list(d.walk()), [])
    assert set(paths(scan)) == {"X", "X (2)", "X/in.txt", "X (2)/in.txt"}
    assert scan.entries["x (2)/in.txt"].parent_id == x2


def test_naming_is_stable_with_known_paths():
    d = FakeDrive()
    old = d.add_file("a.txt", b"old")
    new = d.add_file("a.txt", b"new")
    # 上次同步時，後建立的那個被命名成 a.txt（例如當時第一個還不存在）
    scan = index(list(d.walk()), [], known={new: "a.txt", old: "a (2).txt"})
    assert paths(scan) == {"a.txt": new, "a (2).txt": old}
    # known 的資料夾不一樣（檔案被搬走了）就不沿用
    scan = index(list(d.walk()), [], known={new: "elsewhere/a.txt"})
    assert paths(scan) == {"a.txt": old, "a (2).txt": new}


def test_slash_is_converted():
    d = FakeDrive()
    fid = d.add_file("Q1/Q2 報告.txt", b"1")
    scan = index(list(d.walk()), [])
    assert paths(scan) == {"Q1／Q2 報告.txt": fid}
    assert scan.entries["q1／q2 報告.txt"].name == "Q1/Q2 報告.txt"  # Drive 上的原名保留
    assert "／" in scan.renamed[0][1]


def test_native_export_names():
    d = FakeDrive()
    doc = d.add_native("會議記錄")
    sheet = d.add_native("預算", "spreadsheet")
    clash_file = d.add_file("報告.docx", b"real docx")
    clash_doc = d.add_native("報告")
    d.files["form"] = {"name": "問卷", "parent": "root", "mime": FORM}
    d.files["sc"] = {"name": "捷徑", "parent": "root", "mime": SHORTCUT}
    scan = index(list(d.walk()), [], DEFAULT_EXPORT)
    assert paths(scan) == {
        "會議記錄.docx": doc,
        "預算.xlsx": sheet,
        "報告.docx": clash_file,
        "報告 (Google 文件).docx": clash_doc,
    }
    assert scan.entries["會議記錄.docx"].export_ext == "docx"
    assert scan.entries["報告.docx"].export_ext is None
    skipped = dict(scan.skipped)
    assert "無法匯出" in skipped["問卷"] and skipped["捷徑"] == "捷徑不同步"
    assert [p for p, _ in scan.renamed] == ["報告 (Google 文件).docx"]


def test_native_without_export_config_is_skipped():
    d = FakeDrive()
    d.add_native("會議記錄")
    scan = index(list(d.walk()), [])
    assert scan.entries == {} and "無法匯出" in scan.skipped[0][1]


def test_excluded_and_dropped_children():
    d = FakeDrive()
    x = d.add_folder("node_modules")
    d.add_file("inner.js", b"1", parent=x)
    d.add_file(".DS_Store", b"1")
    scan = index(list(d.walk()), [".DS_Store", "node_modules"])
    assert scan.entries == {} and scan.skipped == []
