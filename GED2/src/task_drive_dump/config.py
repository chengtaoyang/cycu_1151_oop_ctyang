"""讀取並驗證 etc/task_drive_dump.yaml。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from src.google_api.drive_local import DEFAULT_EXPORT, EXPORT_FORMATS

DEFAULT_CONFIG = Path("etc/task_drive_dump.yaml")
DEFAULT_LOCAL_ROOT = "var/task_drive_dump"
DEFAULT_EXCLUDE = [".DS_Store", "~$*", "Icon\r"]
MOVED_KEYS = ("client_secret", "token_store")

# name 會變成本地資料夾名稱與 state 檔名，只允許安全的字元
_NAME_RE = re.compile(r"^[^/\\:\x00]+$")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    account: str  # etc/google_api.yaml 中的帳號名稱
    name: str  # 本地資料夾名稱：local_root/name
    local_root: Path
    drive_path: str = ""  # 「我的雲端硬碟」底下的路徑；空字串＝整個我的雲端硬碟
    drive_id: str | None = None
    exclude: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE))
    max_file_size_mb: int | None = None  # None＝不限制
    google_native_export: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_EXPORT))

    @property
    def dump_dir(self) -> Path:
        return self.local_root / self.name

    @property
    def max_file_size(self) -> int | None:
        return None if self.max_file_size_mb is None else self.max_file_size_mb * 1024 * 1024

    @property
    def drive_label(self) -> str:
        if self.drive_id:
            return f"ID {self.drive_id}"
        return self.drive_path or "整個「我的雲端硬碟」"


def _resolve(path: str | Path, base: Path) -> Path:
    p = Path(path).expanduser()
    return p if p.is_absolute() else (base / p)


def parse(raw: dict | None, base: Path) -> Config:
    raw = raw or {}
    if not isinstance(raw, dict):
        raise ConfigError("設定檔最上層必須是對應表（key: value）")
    moved = [k for k in MOVED_KEYS if k in raw]
    if moved:
        raise ConfigError(f"{', '.join(moved)} 屬於帳號設定，請改到 etc/google_api.yaml")

    account = str(raw.get("account") or "").strip()
    if not account:
        raise ConfigError("請設定 account：要下載哪個 Google 帳號的 Drive（etc/google_api.yaml 中的帳號名稱）")

    name = str(raw.get("name") or account).strip()
    if not _NAME_RE.match(name) or name.startswith("."):
        raise ConfigError(f"name 不合法：{name!r}（不可空白、不可含 / \\ :，不可用 . 開頭）")

    drive_path = str(raw.get("drive_path") or "").strip().strip("/")
    drive_id = str(raw["drive_id"]).strip() if raw.get("drive_id") else None

    exclude = raw.get("exclude")
    if exclude is None:
        exclude = list(DEFAULT_EXCLUDE)
    elif not isinstance(exclude, list):
        raise ConfigError("exclude 必須是清單")

    max_mb = raw.get("max_file_size_mb")
    if max_mb is not None and (not isinstance(max_mb, int) or isinstance(max_mb, bool) or max_mb <= 0):
        raise ConfigError(f"max_file_size_mb 必須是正整數或 null（不限制）：{max_mb!r}")

    export = dict(DEFAULT_EXPORT)
    export.update(raw.get("google_native_export") or {})
    unknown = set(export) - set(DEFAULT_EXPORT)
    if unknown:
        raise ConfigError(f"google_native_export 不支援這些類型：{', '.join(sorted(unknown))}")
    for kind, ext in export.items():
        ext = str(ext).lower().lstrip(".")
        if ext not in EXPORT_FORMATS[kind]:
            raise ConfigError(f"google_native_export.{kind} 不支援 {ext}（可用：{', '.join(EXPORT_FORMATS[kind])}）")
        export[kind] = ext

    return Config(
        account=account,
        name=name,
        local_root=_resolve(raw.get("local_root") or DEFAULT_LOCAL_ROOT, base).resolve(),
        drive_path=drive_path,
        drive_id=drive_id,
        exclude=[str(x) for x in exclude],
        max_file_size_mb=max_mb,
        google_native_export=export,
    )


def load(path: Path | None = None, base: Path | None = None) -> Config:
    base = base or Path.cwd()
    path = _resolve(path or DEFAULT_CONFIG, base)
    if not path.exists():
        raise ConfigError(f"找不到設定檔：{path}（請在專案根目錄執行；第一次使用請先複製範例：cp home/users/etc/task_drive_dump.yaml etc/）")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"設定檔 YAML 格式錯誤：{exc}") from exc
    return parse(raw, base)
