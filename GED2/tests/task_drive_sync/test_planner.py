"""planner.plan() 的決策表（spec.md §4.2），每一列一個測試。純資料，不碰網路與檔案。"""

import pytest

from src.task_drive_sync import planner as P
from src.task_drive_sync.drive import FOLDER_MIME, RemoteEntry, RemoteScan
from src.task_drive_sync.local import LocalEntry, LocalScan
from src.task_drive_sync.naming import key
from src.task_drive_sync.state import State, StateEntry

MAX = 1000


def L(*entries):
    return LocalScan({key(e.path): e for e in entries}, [])


def R(*entries):
    return RemoteScan({key(e.path): e for e in entries})


def S(*entries):
    st = State()
    for e in entries:
        st.put(e)
    return st


def lf(path, data="v1", mtime=1.0):
    return LocalEntry(path, False, len(data), mtime)


def ld(path):
    return LocalEntry(path, True)


def rf(path, data="v1", id=None, mime="text/plain"):
    return RemoteEntry(id or "id-" + path, path.rsplit("/", 1)[-1], path, mime, len(data), "md5-" + data, "2026-11-01T00:00:00.000Z")


def rd(path, id=None):
    return RemoteEntry(id or "id-" + path, path.rsplit("/", 1)[-1], path, FOLDER_MIME, None, None, None)


def sf(path, data="v1", mtime=1.0, id=None):
    return StateEntry(path, False, {"size": len(data), "mtime": mtime, "md5": "md5-" + data},
                      {"id": id or "id-" + path, "size": len(data), "md5": "md5-" + data, "modified_time": "2026-11-01T00:00:00.000Z"})


def sd(path, id=None):
    return StateEntry(path, True, {}, {"id": id or "id-" + path})


def md5_of(contents):
    """假的本地 MD5：path → 'md5-<內容>'。"""
    return lambda path: "md5-" + contents[path]


def kinds(plan):
    return [(a.kind, a.path) for a in plan.actions]


# ---- 決策表 ----------------------------------------------------------------

def test_unchanged():
    p = P.plan(L(lf("a")), R(rf("a")), S(sf("a")), MAX, md5_of({}))
    assert p.actions == [] and p.unchanged == 1


def test_local_new_uploads():
    assert kinds(P.plan(L(lf("a")), R(), S(), MAX, md5_of({}))) == [(P.UPLOAD, "a")]


def test_local_modified_updates_remote():
    p = P.plan(L(lf("a", "v2", mtime=2)), R(rf("a")), S(sf("a")), MAX, md5_of({"a": "v2"}))
    assert kinds(p) == [(P.UPDATE_REMOTE, "a")]


def test_local_touched_but_same_content_only_records():
    p = P.plan(L(lf("a", "v1", mtime=9)), R(rf("a")), S(sf("a")), MAX, md5_of({"a": "v1"}))
    assert kinds(p) == [(P.RECORD, "a")]


def test_remote_new_downloads():
    assert kinds(P.plan(L(), R(rf("a")), S(), MAX, md5_of({}))) == [(P.DOWNLOAD, "a")]


def test_remote_modified_downloads():
    p = P.plan(L(lf("a")), R(rf("a", "v2")), S(sf("a")), MAX, md5_of({}))
    assert kinds(p) == [(P.DOWNLOAD, "a")]


def test_both_modified_same_content_records():
    p = P.plan(L(lf("a", "v2", mtime=2)), R(rf("a", "v2")), S(sf("a")), MAX, md5_of({"a": "v2"}))
    assert kinds(p) == [(P.RECORD, "a")]


def test_both_modified_differently_is_conflict():
    p = P.plan(L(lf("a", "loc", mtime=2)), R(rf("a", "rem")), S(sf("a")), MAX, md5_of({"a": "loc"}))
    assert kinds(p) == [(P.CONFLICT, "a")]


def test_both_new_differently_is_conflict():
    p = P.plan(L(lf("a", "loc")), R(rf("a", "rem")), S(), MAX, md5_of({"a": "loc"}))
    assert kinds(p) == [(P.CONFLICT, "a")]


def test_both_new_same_records():
    p = P.plan(L(lf("a")), R(rf("a")), S(), MAX, md5_of({"a": "v1"}))
    assert kinds(p) == [(P.RECORD, "a")]


def test_local_deleted_is_pending_not_action():
    p = P.plan(L(), R(rf("a")), S(sf("a")), MAX, md5_of({}))
    assert p.actions == []
    assert p.pending == [P.PendingDelete("a", "local", False)]


def test_remote_deleted_is_pending_not_action():
    p = P.plan(L(lf("a")), R(), S(sf("a")), MAX, md5_of({}))
    assert p.actions == []
    assert p.pending == [P.PendingDelete("a", "remote", False)]


def test_local_modified_remote_deleted_reuploads():
    p = P.plan(L(lf("a", "v2", mtime=2)), R(), S(sf("a")), MAX, md5_of({"a": "v2"}))
    assert kinds(p) == [(P.UPLOAD, "a")] and p.pending == []


def test_local_deleted_remote_modified_redownloads():
    p = P.plan(L(), R(rf("a", "v2")), S(sf("a")), MAX, md5_of({}))
    assert kinds(p) == [(P.DOWNLOAD, "a")] and p.pending == []


def test_both_deleted_forgets():
    assert kinds(P.plan(L(), R(), S(sf("a")), MAX, md5_of({}))) == [(P.FORGET, "a")]


# ---- 資料夾 -----------------------------------------------------------------

def test_new_folders_both_ways_parent_first():
    p = P.plan(L(ld("x"), lf("x/a")), R(rd("y"), rf("y/b")), S(), MAX, md5_of({}))
    k = kinds(p)
    assert k.index((P.MKDIR_REMOTE, "x")) < k.index((P.UPLOAD, "x/a"))
    assert k.index((P.MKDIR_LOCAL, "y")) < k.index((P.DOWNLOAD, "y/b"))


def test_deleted_folder_is_pending():
    p = P.plan(L(), R(rd("x"), rf("x/a")), S(sd("x"), sf("x/a")), MAX, md5_of({}))
    assert p.actions == []
    assert {(d.path, d.deleted_on) for d in p.pending} == {("x", "local"), ("x/a", "local")}


def test_deleted_folder_recreated_when_it_has_new_content():
    # 雲端把資料夾 x 整個刪了，但本地在 x 裡新增了檔案 → 補建雲端資料夾並上傳，舊檔仍列待刪
    p = P.plan(L(ld("x"), lf("x/old"), lf("x/new", "n")), R(), S(sd("x"), sf("x/old")), MAX, md5_of({}))
    assert kinds(p) == [(P.MKDIR_REMOTE, "x"), (P.UPLOAD, "x/new")]
    assert [(d.path, d.deleted_on) for d in p.pending] == [("x/old", "remote")]


# ---- 略過 -------------------------------------------------------------------

def test_type_mismatch_blocks_subtree():
    p = P.plan(L(ld("x"), lf("x/a")), R(rf("x")), S(), MAX, md5_of({}))
    assert p.actions == []
    assert [path for path, _ in p.skipped] == ["x"]


@pytest.mark.parametrize(
    "l, r, reason",
    [
        (lf("big", "x" * (MAX + 1)), None, "大小上限"),
        (None, rf("big", "x" * (MAX + 1)), "大小上限"),
    ],
)
def test_skips(l, r, reason):
    p = P.plan(L(*[x for x in [l] if x]), R(*[x for x in [r] if x]), S(), MAX, md5_of({}))
    assert p.actions == [] and reason in p.skipped[0][1]


def test_remote_without_md5_skipped():
    r = RemoteEntry("i", "a", "a", "application/octet-stream", 3, None, None)
    p = P.plan(L(), R(r), S(), MAX, md5_of({}))
    assert p.actions == [] and "MD5" in p.skipped[0][1]


def test_direction_filter():
    p = P.plan(L(lf("up")), R(rf("down")), S(), MAX, md5_of({}))
    assert kinds(p.only("pull")) == [(P.DOWNLOAD, "down")]
    assert kinds(p.only("push")) == [(P.UPLOAD, "up")]
    assert len(p.only("both").actions) == 2
