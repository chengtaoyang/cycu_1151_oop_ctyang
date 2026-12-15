"""讀取並驗證 etc/task_drive_sync.yaml。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from src.google_api.drive_local import DEFAULT_EXPORT, EXPORT_FORMATS  # noqa: F401  重新匯出

DEFAULT_CONFIG = Path("etc/task_drive_sync.yaml")
DEFAULT_LOCAL_ROOT = "var/task_drive_sync"
# 已搬到 etc/google_api.yaml 的設定
MOVED_KEYS = ("client_secret", "token_store")
DEFAULT_EXCLUDE = [".DS_Store", "*.tmp", "~$*", "Icon\r"]
# 組名會變成本地資料夾名稱與 state 檔名，只允許安全的字元
_NAME_RE = re.compile(r"^[^/\\:\x00]+$")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Pair:
    name: str
    local: Path
    drive_path: str | None = None
    drive_id: str | None = None

    @property
    def drive_label(self) -> str:
        """給人看的雲端位置描述。"""
        if self.drive_path and self.drive_id:
            return f"{self.drive_path}（ID {self.drive_id}）"
        return self.drive_path or f"ID {self.drive_id}"


@dataclass(frozen=True)
class Config:
    account: str  # etc/google_api.yaml 中的帳號名稱
    local_root: Path
    pairs: list[Pair]
    exclude: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE))
    max_file_size_mb: int = 250
    google_native_export: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_EXPORT))

    @property
    def max_file_size(self) -> int:
        return self.max_file_size_mb * 1024 * 1024

    def select(self, names: list[str] | None) -> list[Pair]:
        """依 --only 挑出組別；沒指定就回傳全部。"""
        if not names:
            return list(self.pairs)
        known = {p.name: p for p in self.pairs}
        unknown = [n for n in names if n not in known]
        if unknown:
            raise ConfigError(f"設定檔中沒有這些組別：{', '.join(unknown)}（可用：{', '.join(known)}）")
        return [known[n] for n in names]


def _resolve(path: str | Path, base: Path) -> Path:
    p = Path(path).expanduser()
    return p if p.is_absolute() else (base / p)


def parse(raw: dict | None, base: Path) -> Config:
    """把 YAML 內容轉成 Config；相對路徑以 base（專案根目錄）為基準。"""
    raw = raw or {}
    if not isinstance(raw, dict):
        raise ConfigError("設定檔最上層必須是對應表（key: value）")

    moved = [k for k in MOVED_KEYS if k in raw]
    if moved:
        raise ConfigError(f"{', '.join(moved)} 已改到 etc/google_api.yaml 的帳號設定，請從 etc/task_drive_sync.yaml 移除")
    local_root = _resolve(raw.get("local_root") or DEFAULT_LOCAL_ROOT, base)

    raw_pairs = raw.get("pairs") or []
    if not isinstance(raw_pairs, list) or not raw_pairs:
        raise ConfigError("pairs 至少要設定一組同步資料夾")

    pairs: list[Pair] = []
    seen_names: set[str] = set()
    seen_locals: dict[Path, str] = {}
    for i, item in enumerate(raw_pairs, 1):
        if not isinstance(item, dict):
            raise ConfigError(f"pairs 第 {i} 組格式錯誤，應為 name、drive_path 等欄位")
        name = str(item.get("name") or "").strip()
        if not name or not _NAME_RE.match(name) or name.startswith("."):
            raise ConfigError(f"pairs 第 {i} 組的 name 不合法：{name!r}（不可空白、不可含 / \\ :，不可用 . 開頭）")
        if name in seen_names:
            raise ConfigError(f"pairs 的 name 重複：{name}")
        seen_names.add(name)

        drive_path = item.get("drive_path")
        drive_id = item.get("drive_id")
        drive_path = str(drive_path).strip().strip("/") if drive_path is not None else None
        drive_id = str(drive_id).strip() if drive_id is not None else None
        if not drive_path and not drive_id:
            raise ConfigError(f"組別 {name} 必須設定 drive_path 或 drive_id")

        local = _resolve(item["local"], base) if item.get("local") else local_root / name
        local = local.resolve()
        for other_path, other_name in seen_locals.items():
            if local == other_path or local.is_relative_to(other_path) or other_path.is_relative_to(local):
                raise ConfigError(f"組別 {name} 與 {other_name} 的本地資料夾重疊：{local}")
        seen_locals[local] = name

        pairs.append(Pair(name=name, local=local, drive_path=drive_path or None, drive_id=drive_id or None))

    exclude = raw.get("exclude")
    if exclude is None:
        exclude = list(DEFAULT_EXCLUDE)
    elif not isinstance(exclude, list):
        raise ConfigError("exclude 必須是清單")

    max_mb = raw.get("max_file_size_mb", 250)
    if not isinstance(max_mb, int) or isinstance(max_mb, bool) or max_mb <= 0:
        raise ConfigError(f"max_file_size_mb 必須是正整數：{max_mb!r}")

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

    account = str(raw.get("account") or "").strip()
    if not account:
        raise ConfigError("請設定 account：要同步哪個 Google 帳號的 Drive（etc/google_api.yaml 中的帳號名稱）")

    return Config(
        account=account,
        local_root=local_root,
        pairs=pairs,
        exclude=[str(x) for x in exclude],
        max_file_size_mb=max_mb,
        google_native_export=export,
    )


def load(path: Path | None = None, base: Path | None = None) -> Config:
    base = base or Path.cwd()
    path = _resolve(path or DEFAULT_CONFIG, base)
    if not path.exists():
        raise ConfigError(f"找不到設定檔：{path}（請在專案根目錄執行；第一次使用請先複製範例：cp home/users/etc/task_drive_sync.yaml etc/）")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"設定檔 YAML 格式錯誤：{exc}") from exc
    return parse(raw, base)
