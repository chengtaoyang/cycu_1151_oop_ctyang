"""src/google_api/accounts.py：讀取 etc/google_api.yaml。"""

from pathlib import Path

import pytest

from src.google_api import accounts
from src.google_api.accounts import AccountError, parse

REPO = Path(__file__).resolve().parents[2]


def test_defaults_and_overrides():
    accts = parse({
        "client_secret": "~/cs.json",
        "accounts": {
            "work": {"email": "Me@Example.com"},
            "personal": {"client_secret": "~/other.json", "token_store": "file"},
            "bare": None,
        },
    })
    assert accts["work"].email == "me@example.com"
    assert accts["work"].client_secret == Path("~/cs.json").expanduser()
    assert accts["work"].token_store == "auto"
    assert accts["personal"].client_secret == Path("~/other.json").expanduser()
    assert accts["personal"].token_store == "file"
    assert accts["bare"].email is None


@pytest.mark.parametrize("raw", [
    {},
    {"accounts": {}},
    {"accounts": {"bad name": {}}},
    {"accounts": {"../x": {}}},
    {"accounts": {"a": {"email": "no-at-sign"}}},
    {"accounts": {"a": {"token_store": "cloud"}}},
    {"token_store": "cloud", "accounts": {"a": {}}},
])
def test_invalid(raw):
    with pytest.raises(AccountError):
        parse(raw)


def test_get_gives_helpful_errors(tmp_path):
    cfg = tmp_path / "g.yaml"
    cfg.write_text("accounts:\n  work: {}\n", encoding="utf-8")
    assert accounts.get("work", cfg).name == "work"
    with pytest.raises(AccountError, match="沒有指定 account"):
        accounts.get(None, cfg)
    with pytest.raises(AccountError, match="不是 email"):
        accounts.get("me@example.com", cfg)


def test_example_parses():
    accts = accounts.load(REPO / "home/users/etc/google_api.yaml")
    assert accts
