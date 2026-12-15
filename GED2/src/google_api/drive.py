"""Google Drive API 包裝（各任務共用）：查詢（路徑→ID、列出、遞迴走訪）與傳輸（建資料夾、上傳、下載、複製）。

所有呼叫都透過 _execute()，用 googleapiclient 內建的 num_retries 對 429／5xx 做指數退避重試。
唯一的刪除方法是 trash()（丟進 Drive 垃圾桶，30 天內可救回）。
取得連線：src.google_api.open_drive(帳號名稱)。
"""

from __future__ import annotations

import hashlib
import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


FOLDER_MIME = "application/vnd.google-apps.folder"
SHORTCUT_MIME = "application/vnd.google-apps.shortcut"
GOOGLE_APPS_PREFIX = "application/vnd.google-apps."

# Google 原生類型 → google_native_export 的設定鍵
NATIVE_KINDS = {
    "application/vnd.google-apps.document": "document",
    "application/vnd.google-apps.spreadsheet": "spreadsheet",
    "application/vnd.google-apps.presentation": "presentation",
    "application/vnd.google-apps.drawing": "drawing",
}

FILE_FIELDS = "id, name, mimeType, size, md5Checksum, modifiedTime, createdTime, trashed, parents"
NUM_RETRIES = 5
CHUNK_SIZE = 8 * 1024 * 1024
RESUMABLE_THRESHOLD = 5 * 1024 * 1024  # 超過 5 MB 用 resumable upload


class DriveError(RuntimeError):
    pass


class ExportTooLarge(DriveError):
    """Google 原生檔超過 Drive API 的匯出上限（10 MB）。"""


@dataclass(frozen=True)
class RemoteEntry:
    id: str
    name: str
    path: str  # 相對於同步根資料夾，用 / 分隔
    mime_type: str
    size: int | None
    md5: str | None
    modified_time: str | None
    parent_id: str | None = None
    created_time: str | None = None
    export_ext: str | None = None  # Google 原生檔匯出的副檔名（index() 填入）

    @property
    def is_folder(self) -> bool:
        return self.mime_type == FOLDER_MIME

    @property
    def is_shortcut(self) -> bool:
        return self.mime_type == SHORTCUT_MIME

    @property
    def native_kind(self) -> str | None:
        """Google 原生且可匯出的類型（document 等）；不是就回傳 None。"""
        return NATIVE_KINDS.get(self.mime_type)

    @property
    def is_google_native(self) -> bool:
        return self.mime_type.startswith(GOOGLE_APPS_PREFIX) and not (self.is_folder or self.is_shortcut)


def quote(value: str) -> str:
    """Drive 查詢字串中的字串常值：跳脫 \\ 與 '。"""
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _entry(f: dict, parent_path: str, parent_id: str | None = None) -> RemoteEntry:
    size = f.get("size")
    return RemoteEntry(
        id=f["id"],
        name=f["name"],
        path=f"{parent_path}/{f['name']}" if parent_path else f["name"],
        mime_type=f["mimeType"],
        size=int(size) if size is not None else None,
        md5=f.get("md5Checksum"),
        modified_time=f.get("modifiedTime"),
        parent_id=parent_id,
        created_time=f.get("createdTime"),
    )


class Drive:
    def __init__(self, service):
        self._service = service
        self._files = service.files()

    @classmethod
    def from_credentials(cls, creds) -> "Drive":
        from googleapiclient.discovery import build

        return cls(build("drive", "v3", credentials=creds, cache_discovery=False))

    def email(self) -> str:
        """實際登入的 Google 帳號。"""
        return self._execute(self._service.about().get(fields="user(emailAddress)"))["user"]["emailAddress"]

    def _execute(self, request):
        from googleapiclient.errors import HttpError

        try:
            return request.execute(num_retries=NUM_RETRIES)
        except HttpError as exc:
            raise DriveError(f"Drive API 錯誤（HTTP {exc.resp.status}）：{exc.reason}") from exc

    def _list(self, q: str, fields: str = FILE_FIELDS) -> Iterator[dict]:
        token = None
        while True:
            resp = self._execute(
                self._files.list(
                    q=q,
                    spaces="drive",
                    pageSize=1000,
                    pageToken=token,
                    fields=f"nextPageToken, files({fields})",
                    orderBy="folder, name",
                )
            )
            yield from resp.get("files", [])
            token = resp.get("nextPageToken")
            if not token:
                return

    def get(self, file_id: str) -> dict:
        return self._execute(self._files.get(fileId=file_id, fields=FILE_FIELDS))

    def get_folder(self, folder_id: str) -> dict:
        """用 ID 取得資料夾，並確認它真的是未刪除的資料夾。"""
        f = self.get(folder_id)
        if f.get("mimeType") != FOLDER_MIME:
            raise DriveError(f"ID {folder_id}（{f.get('name')}）不是資料夾")
        if f.get("trashed"):
            raise DriveError(f"資料夾 {f.get('name')}（ID {folder_id}）在 Drive 垃圾桶中")
        return f

    def resolve_path(self, path: str) -> str:
        """「我的雲端硬碟」底下的路徑（例如 工作/B）→ 資料夾 ID。空字串代表根目錄。"""
        parent = "root"
        walked: list[str] = []
        for part in [p for p in path.strip("/").split("/") if p]:
            q = (
                f"name = {quote(part)} and {quote(parent)} in parents "
                f"and mimeType = {quote(FOLDER_MIME)} and trashed = false"
            )
            found = list(self._list(q, fields="id, name"))
            walked.append(part)
            where = "/".join(walked)
            if not found:
                raise DriveError(f"Drive 上找不到資料夾：{where}")
            if len(found) > 1:
                ids = ", ".join(f["id"] for f in found)
                raise DriveError(f"Drive 上有 {len(found)} 個同名資料夾 {where}（ID：{ids}），請在設定檔改用 drive_id 指定")
            parent = found[0]["id"]
        return parent

    def children(self, folder_id: str, parent_path: str = "") -> list[RemoteEntry]:
        """列出資料夾的直接子項目（不含垃圾桶），資料夾排前面。"""
        q = f"{quote(folder_id)} in parents and trashed = false"
        return [_entry(f, parent_path, folder_id) for f in self._list(q)]

    def walk(self, folder_id: str) -> Iterator[RemoteEntry]:
        """遞迴列出資料夾底下所有項目（含子資料夾本身），path 相對於 folder_id。"""
        stack = [(folder_id, "")]
        seen = {folder_id}
        while stack:
            fid, prefix = stack.pop()
            for e in self.children(fid, prefix):
                yield e
                if e.is_folder and e.id not in seen:
                    seen.add(e.id)
                    stack.append((e.id, e.path))

    # ---- 寫入 ------------------------------------------------------------

    def create_folder(self, name: str, parent_id: str) -> dict:
        body = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}
        return self._execute(self._files.create(body=body, fields=FILE_FIELDS))

    def upload(
        self,
        local_path: Path,
        *,
        name: str | None = None,
        parent_id: str | None = None,
        file_id: str | None = None,
        modified_time: str | None = None,
    ) -> dict:
        """file_id 為 None 時在 parent_id 底下新建；否則更新該檔案的內容（file ID 不變，Drive 保留舊版紀錄）。"""
        from googleapiclient.http import MediaFileUpload

        size = local_path.stat().st_size
        mime = mimetypes.guess_type(local_path.name)[0] or "application/octet-stream"
        media = MediaFileUpload(
            str(local_path), mimetype=mime, resumable=size > RESUMABLE_THRESHOLD, chunksize=CHUNK_SIZE
        )
        body: dict = {}
        if modified_time:
            body["modifiedTime"] = modified_time
        if file_id:
            req = self._files.update(fileId=file_id, body=body, media_body=media, fields=FILE_FIELDS)
        else:
            if not (name and parent_id):
                raise ValueError("新建檔案需要 name 與 parent_id")
            body.update(name=name, parents=[parent_id])
            req = self._files.create(body=body, media_body=media, fields=FILE_FIELDS)
        return self._execute(req)

    def trash(self, file_id: str) -> dict:
        """丟進 Drive 垃圾桶（不永久刪除）。資料夾會連同內容一起進垃圾桶。"""
        return self._execute(self._files.update(fileId=file_id, body={"trashed": True}, fields=FILE_FIELDS))

    def copy(self, file_id: str, name: str) -> dict:
        """在同一個資料夾中複製一份（衝突時保留雲端舊版用）。"""
        return self._execute(self._files.copy(fileId=file_id, body={"name": name}, fields=FILE_FIELDS))

    def export(self, file_id: str, mime_type: str, dest: Path) -> None:
        """把 Google 原生檔匯出成指定格式，寫到 dest。超過 10 MB 上限時丟 ExportTooLarge。"""
        from googleapiclient.errors import HttpError
        from googleapiclient.http import MediaIoBaseDownload

        with open(dest, "wb") as fh:
            dl = MediaIoBaseDownload(fh, self._files.export_media(fileId=file_id, mimeType=mime_type), chunksize=CHUNK_SIZE)
            done = False
            try:
                while not done:
                    _, done = dl.next_chunk(num_retries=NUM_RETRIES)
            except HttpError as exc:
                if "exportSizeLimitExceeded" in str(exc.content) or "too large" in str(exc.reason).lower():
                    raise ExportTooLarge("超過 Google 的匯出上限（10 MB）") from exc
                raise DriveError(f"匯出失敗（HTTP {exc.resp.status}）：{exc.reason}") from exc

    def download(self, file_id: str, dest: Path) -> str:
        """下載到 dest（會覆蓋），回傳寫入內容的 MD5。"""
        from googleapiclient.errors import HttpError
        from googleapiclient.http import MediaIoBaseDownload

        h = hashlib.md5()
        with open(dest, "wb") as fh:
            writer = _HashingWriter(fh, h)
            dl = MediaIoBaseDownload(writer, self._files.get_media(fileId=file_id), chunksize=CHUNK_SIZE)
            done = False
            try:
                while not done:
                    _, done = dl.next_chunk(num_retries=NUM_RETRIES)
            except HttpError as exc:
                raise DriveError(f"下載失敗（HTTP {exc.resp.status}）：{exc.reason}") from exc
        return h.hexdigest()


class _HashingWriter:
    def __init__(self, fh, h):
        self._fh, self._h = fh, h

    def write(self, data: bytes) -> int:
        self._h.update(data)
        return self._fh.write(data)


# ---- 雲端清單整理 ---------------------------------------------------------
