"""Google API 共用層：帳號、登入與 token、Gmail 與 Drive 的 API 包裝。

任務程式只要指定帳號名稱（etc/google_api.yaml 中的名稱）：

    from src.google_api import open_gmail, open_drive
    gmail = open_gmail("rosa")      # Gmail 唯讀
    drive = open_drive("personal")  # Drive 讀寫

說明見 src/google_api/README.md。
"""

from __future__ import annotations

from pathlib import Path

from .accounts import AccountError  # noqa: F401
from .oauth import AuthError  # noqa: F401

# 任務層要攔的錯誤：帳號設定錯誤或登入失敗
ERRORS = (AccountError, AuthError)


def open_gmail(account: str, accounts_file: Path | None = None, interactive: bool = True):
    from . import accounts, oauth
    from .gmail import Gmail

    acct = accounts.get(account, accounts_file)
    return Gmail(oauth.get_credentials(acct, "gmail", interactive))


def open_drive(account: str, accounts_file: Path | None = None, interactive: bool = True):
    from . import accounts, oauth
    from .drive import Drive

    acct = accounts.get(account, accounts_file)
    return Drive.from_credentials(oauth.get_credentials(acct, "drive", interactive))
