"""讀取 etc/google_api.yaml：這個專案可以使用的 Google 帳號。

帳號與任務分開：這裡只定義「有哪些帳號、用哪份 OAuth client、token 存哪」，
各任務（task_gmail_bills、task_drive_sync…）在自己的設定檔用 account: <帳號名稱> 指定要用哪一個。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

DEFAULT_CONFIG = Path("etc/google_api.yaml")
CONFIG_DIR = Path("~/.config/google_api")
DEFAULT_CLIENT_SECRET = CONFIG_DIR / "client_secret.json"
TOKEN_STORE_MODES = ("auto", "keyring", "file")

# 帳號名稱會出現在鑰匙圈項目名稱與 token 檔路徑中，只允許安全的字元
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class AccountError(ValueError):
    pass


@dataclass(frozen=True)
class Account:
    name: str  # 設定檔裡的名稱，例如 rosa
    email: str | None  # 只用來在登入畫面預先帶入，以及登入後核對
    client_secret: Path
    token_store: str = "auto"

    @property
    def token_dir(self) -> Path:
        return CONFIG_DIR.expanduser() / self.name


def _token_store(value, where: str) -> str:
    mode = str(value or "auto").strip().lower()
    if mode not in TOKEN_STORE_MODES:
        raise AccountError(f"{where}的 token_store 只能是 {'、'.join(TOKEN_STORE_MODES)}：{value!r}")
    return mode


def parse(raw: dict | None) -> dict[str, Account]:
    raw = raw or {}
    if not isinstance(raw, dict):
        raise AccountError("etc/google_api.yaml 最上層必須是對應表（key: value）")
    default_secret = Path(raw.get("client_secret") or DEFAULT_CLIENT_SECRET).expanduser()
    default_store = _token_store(raw.get("token_store"), "最上層")

    items = raw.get("accounts") or {}
    if not isinstance(items, dict) or not items:
        raise AccountError("etc/google_api.yaml 的 accounts 至少要設定一個帳號")
    accounts: dict[str, Account] = {}
    for name, item in items.items():
        name = str(name)
        if not _NAME_RE.match(name):
            raise AccountError(f"帳號名稱只能用英數字、- 和 _，且以英數字開頭：{name!r}")
        item = item or {}
        if not isinstance(item, dict):
            raise AccountError(f"帳號 {name} 的格式錯誤，應為 email、client_secret 等欄位")
        email = item.get("email")
        email = str(email).strip().lower() if email else None
        if email and "@" not in email:
            raise AccountError(f"帳號 {name} 的 email 格式錯誤：{email!r}")
        accounts[name] = Account(
            name=name,
            email=email,
            client_secret=Path(item.get("client_secret") or default_secret).expanduser(),
            token_store=_token_store(item.get("token_store") or default_store, f"帳號 {name} "),
        )
    return accounts


def load(path: Path | None = None, base: Path | None = None) -> dict[str, Account]:
    base = base or Path.cwd()
    path = Path(path or DEFAULT_CONFIG).expanduser()
    if not path.is_absolute():
        path = base / path
    if not path.exists():
        raise AccountError(f"找不到帳號設定檔：{path}（請在專案根目錄執行；第一次使用請先複製範例：cp home/users/etc/google_api.yaml etc/）")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise AccountError(f"{path} YAML 格式錯誤：{exc}") from exc
    return parse(raw)


def get(name: str | None, path: Path | None = None, base: Path | None = None) -> Account:
    """依名稱取得帳號；任務設定檔沒填或填錯時給出明確的錯誤。"""
    accounts = load(path, base)
    if not name:
        raise AccountError(f"任務設定檔沒有指定 account（可用：{', '.join(accounts)}）")
    if name not in accounts:
        hint = "；account 要填 etc/google_api.yaml 裡的帳號名稱，不是 email" if "@" in str(name) else ""
        raise AccountError(f"etc/google_api.yaml 中沒有帳號 {name!r}（可用：{', '.join(accounts)}）{hint}")
    return accounts[name]
