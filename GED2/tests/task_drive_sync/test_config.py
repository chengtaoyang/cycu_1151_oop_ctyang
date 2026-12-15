from pathlib import Path

import pytest

from src.task_drive_sync.config import DEFAULT_EXPORT, ConfigError, load, parse

REPO = Path(__file__).resolve().parents[2]


def _pairs(*items):
    return {"account": "personal", "pairs": list(items)}


def test_defaults(tmp_path):
    cfg = parse(_pairs({"name": "A", "drive_path": "/A/"}), tmp_path)
    (pair,) = cfg.pairs
    assert pair.drive_path == "A"
    assert pair.drive_id is None
    assert pair.local == (tmp_path / "var/task_drive_sync/A").resolve()
    assert cfg.account == "personal"
    assert cfg.max_file_size == 250 * 1024 * 1024
    assert cfg.google_native_export == DEFAULT_EXPORT
    assert ".DS_Store" in cfg.exclude


def test_custom_local_and_drive_id(tmp_path):
    cfg = parse(
        {"account": "a", "local_root": "x", "pairs": [{"name": "B", "drive_id": "abc", "local": "elsewhere/B"}]},
        tmp_path,
    )
    (pair,) = cfg.pairs
    assert pair.drive_id == "abc"
    assert pair.local == (tmp_path / "elsewhere/B").resolve()
    assert pair.drive_label == "ID abc"


@pytest.mark.parametrize(
    "raw, msg",
    [
        ({}, "至少要設定一組"),
        (_pairs({"name": "A"}), "drive_path 或 drive_id"),
        (_pairs({"name": "a/b", "drive_path": "x"}), "name 不合法"),
        (_pairs({"name": ".state", "drive_path": "x"}), "name 不合法"),
        (_pairs({"name": "A", "drive_path": "x"}, {"name": "A", "drive_path": "y"}), "name 重複"),
        (_pairs({"name": "A", "drive_path": "x", "local": "d"}, {"name": "B", "drive_path": "y", "local": "d/sub"}), "重疊"),
        ({**_pairs({"name": "A", "drive_path": "x"}), "max_file_size_mb": 0}, "正整數"),
        ({**_pairs({"name": "A", "drive_path": "x"}), "google_native_export": {"form": "pdf"}}, "不支援"),
        ({**_pairs({"name": "A", "drive_path": "x"}), "google_native_export": {"document": "xlsx"}}, "不支援 xlsx"),
    ],
)
def test_invalid(tmp_path, raw, msg):
    with pytest.raises(ConfigError, match=msg):
        parse(raw, tmp_path)


def test_select(tmp_path):
    cfg = parse(_pairs({"name": "A", "drive_path": "a"}, {"name": "B", "drive_path": "b"}), tmp_path)
    assert [p.name for p in cfg.select(None)] == ["A", "B"]
    assert [p.name for p in cfg.select(["B"])] == ["B"]
    with pytest.raises(ConfigError, match="沒有這些組別：C"):
        cfg.select(["C"])


def test_example_config_is_valid():
    """範例 home/users/etc/task_drive_sync.yaml 要能通過驗證（etc/ 不進 Git，測試不依賴它）。"""
    cfg = load(REPO / "home/users/etc/task_drive_sync.yaml", base=REPO)
    assert cfg.pairs


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError, match="home/users/etc/task_drive_sync.yaml"):
        load(base=tmp_path)



def test_account_required_and_moved_keys(tmp_path):
    base = {"pairs": [{"name": "A", "drive_path": "A"}]}
    with pytest.raises(ConfigError, match="account"):
        parse(base, tmp_path)
    for moved in ("client_secret", "token_store"):
        with pytest.raises(ConfigError, match="google_api.yaml"):
            parse({**base, "account": "x", moved: "y"}, tmp_path)
