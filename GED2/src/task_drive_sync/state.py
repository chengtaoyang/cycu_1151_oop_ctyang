"""同步狀態（S）：每組一個 JSON 檔，記錄上次同步完成時兩邊的快照。

檔案位置：var/task_drive_sync/.state/<組名>.json
格式：
{
  "version": 1,
  "root_id": "<雲端資料夾 ID>",
  "local": "<本地資料夾絕對路徑>",
  "updated": "2026-11-27T09:30:00",
  "entries": {
    "<相對路徑>": {
      "is_dir": false,
      "local":  {"size": 123, "mtime": 1764200000.0, "md5": "..."},
      "remote": {"id": "...", "size": 123, "md5": "...", "modified_time": "..."},
      "export": false     # true：Google 原生檔的匯出檔（單向，雲端 → 本地）
    }
  },
  "backups": {"<雲端備份檔 ID>": "<備份檔路徑>"}   # 衝突時留在雲端的舊版，不下載
}
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .naming import key

VERSION = 1


class StateError(RuntimeError):
    pass


@dataclass
class StateEntry:
    path: str
    is_dir: bool
    local: dict | None = None  # size, mtime, md5（資料夾只有空 dict）
    remote: dict | None = None  # id, size, md5, modified_time
    export: bool = False  # Google 原生檔的匯出檔

    def to_json(self) -> dict:
        d = {"is_dir": self.is_dir, "local": self.local, "remote": self.remote}
        if self.export:
            d["export"] = True
        return d


@dataclass
class State:
    root_id: str | None = None
    local: str | None = None
    entries: dict[str, StateEntry] = field(default_factory=dict)  # key(path) → entry
    backups: dict[str, str] = field(default_factory=dict)

    def get(self, k: str) -> StateEntry | None:
        return self.entries.get(k)

    def put(self, entry: StateEntry) -> None:
        self.entries[key(entry.path)] = entry

    def known_paths(self) -> dict[str, str]:
        """{雲端 file ID: 本地路徑}，讓 index() 沿用上次的命名。"""
        return {e.remote["id"]: e.path for e in self.entries.values() if e.remote and e.remote.get("id")}

    def forget(self, k: str) -> None:
        self.entries.pop(k, None)

    def to_json(self) -> dict:
        return {
            "version": VERSION,
            "root_id": self.root_id,
            "local": self.local,
            "updated": datetime.now().isoformat(timespec="seconds"),
            "entries": {e.path: e.to_json() for e in sorted(self.entries.values(), key=lambda e: e.path)},
            "backups": self.backups,
        }


def load(path: Path) -> State:
    """讀取 state；檔案不存在時回傳空的 State（代表第一次同步）。"""
    if not path.exists():
        return State()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StateError(f"同步狀態檔損壞：{path}（{exc}）。為了安全不會繼續；請檢查或移走這個檔案後重跑。") from exc
    if raw.get("version") != VERSION:
        raise StateError(f"同步狀態檔版本不符：{path}")
    st = State(root_id=raw.get("root_id"), local=raw.get("local"), backups=dict(raw.get("backups") or {}))
    for p, e in (raw.get("entries") or {}).items():
        st.put(StateEntry(p, bool(e["is_dir"]), e.get("local"), e.get("remote"), bool(e.get("export"))))
    return st


def save(state: State, path: Path) -> None:
    """原子寫入：先寫暫存檔再 rename，寫到一半中斷也不會留下壞掉的 state。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state.to_json(), ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
