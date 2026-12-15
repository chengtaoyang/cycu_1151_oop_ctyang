"""Gmail API 的唯讀包裝（各任務共用）：搜尋、讀信、下載附件。

取得連線：src.google_api.open_gmail(帳號名稱)。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parseaddr
from typing import Iterator

from googleapiclient.discovery import build


@dataclass
class Attachment:
    filename: str
    mime_type: str
    attachment_id: str | None
    data: bytes | None = None  # 小附件可能直接內嵌在 payload


@dataclass
class Message:
    id: str
    received: datetime  # 本地時區
    sender: str  # 只有 email 位址，小寫
    subject: str
    text: str = ""
    html: str = ""
    attachments: list[Attachment] = field(default_factory=list)

    @property
    def pdf_attachments(self) -> list[Attachment]:
        return [
            a
            for a in self.attachments
            if a.mime_type == "application/pdf" or a.filename.lower().endswith(".pdf")
        ]


def _b64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _decode_text(part: dict) -> str:
    raw = _b64(part["body"].get("data", ""))
    charset = "utf-8"
    for h in part.get("headers", []):
        if h["name"].lower() == "content-type" and "charset=" in h["value"].lower():
            charset = h["value"].lower().split("charset=")[1].split(";")[0].strip(' "')
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _walk(part: dict, msg: Message) -> None:
    mime = part.get("mimeType", "")
    filename = part.get("filename") or ""
    body = part.get("body", {})
    if filename:
        msg.attachments.append(
            Attachment(
                filename=filename,
                mime_type=mime,
                attachment_id=body.get("attachmentId"),
                data=_b64(body["data"]) if body.get("data") else None,
            )
        )
    elif mime == "text/plain" and body.get("data"):
        msg.text += _decode_text(part)
    elif mime == "text/html" and body.get("data"):
        msg.html += _decode_text(part)
    for sub in part.get("parts", []) or []:
        _walk(sub, msg)


class Gmail:
    def __init__(self, credentials):
        self._svc = build("gmail", "v1", credentials=credentials, cache_discovery=False)

    def email(self) -> str:
        """實際登入的信箱位址。"""
        return self._svc.users().getProfile(userId="me").execute()["emailAddress"]

    def search(self, query: str) -> Iterator[str]:
        """依 Gmail 搜尋語法列出符合的 message ID。"""
        token = None
        while True:
            resp = (
                self._svc.users()
                .messages()
                .list(userId="me", q=query, maxResults=100, pageToken=token)
                .execute()
            )
            for m in resp.get("messages", []):
                yield m["id"]
            token = resp.get("nextPageToken")
            if not token:
                return

    def get(self, message_id: str) -> Message:
        raw = self._svc.users().messages().get(userId="me", id=message_id, format="full").execute()
        headers = {h["name"].lower(): h["value"] for h in raw["payload"].get("headers", [])}
        msg = Message(
            id=raw["id"],
            received=datetime.fromtimestamp(int(raw["internalDate"]) / 1000).astimezone(),
            sender=parseaddr(headers.get("from", ""))[1].lower(),
            subject=headers.get("subject", ""),
        )
        _walk(raw["payload"], msg)
        return msg

    def attachment_bytes(self, message_id: str, att: Attachment) -> bytes:
        if att.data is not None:
            return att.data
        resp = (
            self._svc.users()
            .messages()
            .attachments()
            .get(userId="me", messageId=message_id, id=att.attachment_id)
            .execute()
        )
        return _b64(resp["data"])
