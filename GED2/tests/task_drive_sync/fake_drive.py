"""記憶體中的假 Drive，介面跟 src.task_drive_sync.drive.Drive 的同步相關方法一致。"""

from __future__ import annotations

import hashlib
import itertools
from pathlib import Path

from src.task_drive_sync.drive import FOLDER_MIME, RemoteEntry

ROOT = "root"


class FakeDrive:
    def __init__(self):
        self._ids = itertools.count(1)
        self.files: dict[str, dict] = {ROOT: {"name": "", "parent": None, "mime": FOLDER_MIME}}
        self.calls: list[str] = []
        self.trashed: dict[str, dict] = {}

    # ---- 建測試資料用 ----
    def add_folder(self, name, parent=ROOT):
        return self.create_folder(name, parent)["id"]

    def add_file(self, name, data: bytes, parent=ROOT, mime="text/plain", modified="2026-11-01T00:00:00.000Z"):
        n = next(self._ids)
        fid = f"f{n}"
        self.files[fid] = {"name": name, "parent": parent, "mime": mime, "data": data, "modified": modified,
                           "created": f"2026-01-01T{n:08d}"}  # 只用來排序：越晚建立越大
        return fid

    def add_native(self, name, kind="document", parent=ROOT, modified="2026-11-01T00:00:00.000Z"):
        """Google 原生檔：沒有實體內容；export() 會依名稱與修改時間產生內容。"""
        n = next(self._ids)
        fid = f"g{n}"
        self.files[fid] = {"name": name, "parent": parent, "mime": f"application/vnd.google-apps.{kind}",
                           "modified": modified, "created": f"2026-01-01T{n:08d}"}
        return fid

    def tree(self, root=ROOT) -> dict[str, bytes | None]:
        """{相對路徑: 內容}，資料夾的內容為 None。"""
        return {e.path: (None if e.is_folder else self.files[e.id].get("data")) for e in self.walk(root)}

    # ---- Drive 介面 ----
    def _entry(self, fid, path):
        f = self.files[fid]
        data = f.get("data")
        return RemoteEntry(
            id=fid,
            name=f["name"],
            path=path,
            mime_type=f["mime"],
            size=len(data) if data is not None else None,
            md5=hashlib.md5(data).hexdigest() if data is not None else None,
            modified_time=f.get("modified"),
            parent_id=f["parent"],
            created_time=f.get("created"),
        )

    def walk(self, root=ROOT):
        stack = [(root, "")]
        while stack:
            fid, prefix = stack.pop()
            for cid, c in list(self.files.items()):
                if c["parent"] != fid:
                    continue
                path = f"{prefix}/{c['name']}" if prefix else c["name"]
                yield self._entry(cid, path)
                if c["mime"] == FOLDER_MIME:
                    stack.append((cid, path))

    def _resp(self, fid):
        e = self._entry(fid, "")
        out = {"id": fid, "name": e.name, "mimeType": e.mime_type, "modifiedTime": e.modified_time}
        if e.size is not None:
            out.update(size=str(e.size), md5Checksum=e.md5)
        return out

    def get(self, file_id):
        if file_id in self.trashed:
            return {"id": file_id, "trashed": True}
        return {**self._resp(file_id), "trashed": False}

    def children(self, folder_id, parent_path=""):
        out = []
        for cid, c in list(self.files.items()):
            if c["parent"] == folder_id:
                out.append(self._entry(cid, f"{parent_path}/{c['name']}" if parent_path else c["name"]))
        return out

    def trash(self, file_id):
        """丟垃圾桶：連同子項目一起從清單中消失。"""
        for cid in [c for c, f in self.files.items() if f["parent"] == file_id]:
            self.trash(cid)
        self.trashed[file_id] = self.files.pop(file_id)
        self.calls.append(f"trash {self.trashed[file_id]['name']}")
        return {"id": file_id, "trashed": True}

    def get_folder(self, folder_id):
        return {"id": folder_id, **self.files[folder_id]}

    def resolve_path(self, path):
        return ROOT if not path else next(i for i, f in self.files.items() if f["name"] == path and f["mime"] == FOLDER_MIME)

    def edit(self, fid, data: bytes, modified="2026-12-01T00:00:00.000Z"):
        self.files[fid].update(data=data, modified=modified)

    def remove(self, fid):
        """模擬使用者在 Drive 上刪除（含子項目）。"""
        for cid in [c for c, f in self.files.items() if f["parent"] == fid]:
            self.remove(cid)
        del self.files[fid]

    def find(self, path, root=ROOT):
        return next(e.id for e in self.walk(root) if e.path == path)

    def create_folder(self, name, parent_id):
        n = next(self._ids)
        fid = f"d{n}"
        self.files[fid] = {"name": name, "parent": parent_id, "mime": FOLDER_MIME, "created": f"2026-01-01T{n:08d}"}
        self.calls.append(f"mkdir {name}")
        return self._resp(fid)

    def upload(self, local_path: Path, *, name=None, parent_id=None, file_id=None, modified_time=None):
        data = Path(local_path).read_bytes()
        if file_id:
            self.files[file_id].update(data=data, modified=modified_time)
            self.calls.append(f"update {self.files[file_id]['name']}")
        else:
            file_id = self.add_file(name, data, parent_id, modified=modified_time)
            self.calls.append(f"create {name}")
        return self._resp(file_id)

    def copy(self, file_id, name):
        src = self.files[file_id]
        fid = self.add_file(name, src["data"], src["parent"], src["mime"], src.get("modified"))
        self.calls.append(f"copy {src['name']} -> {name}")
        return self._resp(fid)

    def export(self, file_id, mime_type, dest: Path):
        f = self.files[file_id]
        if f.get("too_large"):
            from src.task_drive_sync.drive import ExportTooLarge

            raise ExportTooLarge("超過 Google 的匯出上限（10 MB）")
        Path(dest).write_bytes(f"export of {f['name']} @ {f['modified']} as {mime_type}".encode())
        self.calls.append(f"export {f['name']}")

    def download(self, file_id, dest: Path):
        data = self.files[file_id]["data"]
        Path(dest).write_bytes(data)
        self.calls.append(f"download {self.files[file_id]['name']}")
        return hashlib.md5(data).hexdigest()
