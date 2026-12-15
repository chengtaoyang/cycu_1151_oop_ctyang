import pytest

from src.task_drive_sync import state
from src.task_drive_sync.naming import key


def test_missing_file_is_empty_state(tmp_path):
    st = state.load(tmp_path / "nope.json")
    assert st.entries == {} and st.root_id is None


def test_round_trip(tmp_path):
    p = tmp_path / ".state" / "A.json"
    st = state.State(root_id="r1", local="/x")
    st.put(state.StateEntry("資料夾", True, {}, {"id": "d1"}))
    st.put(state.StateEntry("資料夾/報告.docx", False, {"size": 3, "mtime": 1.5, "md5": "m"}, {"id": "f1", "md5": "m"}))
    st.backups["b1"] = "資料夾/報告 (雲端備份 2026-11-27 0930).docx"
    state.save(st, p)
    assert not list(p.parent.glob("*.tmp"))

    got = state.load(p)
    assert got.root_id == "r1" and got.local == "/x"
    assert got.get(key("資料夾/報告.docx")).local["mtime"] == 1.5
    assert got.get(key("資料夾")).is_dir
    assert got.backups == st.backups
    got.forget(key("資料夾"))
    assert got.get(key("資料夾")) is None


def test_corrupt_file_stops(tmp_path):
    p = tmp_path / "A.json"
    p.write_text("{not json")
    with pytest.raises(state.StateError, match="損壞"):
        state.load(p)
