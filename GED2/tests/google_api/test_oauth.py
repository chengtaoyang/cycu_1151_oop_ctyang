"""src/google_api/oauth.py：token 存放位置的選擇、檔案權限、遠端判斷。不連 Google。"""

import stat

import pytest

from src.google_api import oauth
from src.google_api.accounts import Account
from src.google_api.oauth import AuthError, FileStore, choose_store, is_remote_session, remote_port


class FakeKeyring:
    def __init__(self, ok: bool):
        self.ok = ok
        self.label = "fake keyring"

    def available(self) -> bool:
        return self.ok


def test_auto_prefers_existing_token_file(tmp_path):
    fs = FileStore(tmp_path / "token.json")
    fs.save("{}")
    assert choose_store("auto", FakeKeyring(True), fs) is fs


def test_auto_uses_keyring_when_available(tmp_path):
    kr = FakeKeyring(True)
    assert choose_store("auto", kr, FileStore(tmp_path / "token.json")) is kr
    assert choose_store(None, kr, FileStore(tmp_path / "token.json")) is kr


def test_auto_falls_back_to_file_when_keyring_unusable(tmp_path):
    fs = FileStore(tmp_path / "token.json")
    assert choose_store("auto", FakeKeyring(False), fs) is fs


def test_forced_modes(tmp_path):
    fs = FileStore(tmp_path / "token.json")
    kr = FakeKeyring(True)
    assert choose_store("file", kr, fs) is fs
    assert choose_store("KEYRING", kr, fs) is kr
    with pytest.raises(AuthError):
        choose_store("keyring", FakeKeyring(False), fs)
    with pytest.raises(AuthError):
        choose_store("cloud", kr, fs)


def test_file_store_roundtrip_and_permissions(tmp_path):
    fs = FileStore(tmp_path / "sub" / "token.json")
    assert fs.load() is None
    fs.save('{"a": 1}')
    assert fs.load() == '{"a": 1}'
    assert stat.S_IMODE(fs.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(fs.path.parent.stat().st_mode) == 0o700
    fs.save('{"a": 2}')
    assert fs.load() == '{"a": 2}'
    assert [p.name for p in fs.path.parent.iterdir()] == ["token.json"]  # 沒有殘留暫存檔
    assert fs.delete() is True
    assert fs.delete() is False


@pytest.mark.parametrize(
    "env, platform, expected",
    [
        ({"SSH_CONNECTION": "1.2.3.4 5 6.7.8.9 22", "DISPLAY": ":0"}, "linux", True),
        ({"SSH_TTY": "/dev/pts/0"}, "darwin", True),
        ({}, "linux", True),
        ({"DISPLAY": ":0"}, "linux", False),
        ({"WAYLAND_DISPLAY": "wayland-0"}, "linux", False),
        ({}, "darwin", False),
    ],
)
def test_is_remote_session(env, platform, expected):
    assert is_remote_session(env, platform) is expected


def test_remote_port():
    assert remote_port({}) == oauth.DEFAULT_REMOTE_PORT
    assert remote_port({"GOOGLE_OAUTH_PORT": "9000"}) == 9000
    for bad in ("abc", "80", "70000"):
        with pytest.raises(AuthError):
            remote_port({"GOOGLE_OAUTH_PORT": bad})


def _account(tmp_path, monkeypatch, name="work"):
    monkeypatch.setattr("src.google_api.accounts.CONFIG_DIR", tmp_path)
    return Account(name=name, email=None, client_secret=tmp_path / "cs.json")


def test_tokens_are_separate_per_account_and_service(tmp_path, monkeypatch):
    a, b = _account(tmp_path, monkeypatch, "work"), _account(tmp_path, monkeypatch, "personal")
    kr, fs = oauth.stores(a, "gmail")
    assert (kr.service, kr.user) == ("google_api", "work/gmail")
    assert fs.path == tmp_path / "work" / "gmail.json"
    assert oauth.stores(a, "drive")[1].path == tmp_path / "work" / "drive.json"
    assert oauth.stores(b, "gmail")[0].user == "personal/gmail"
    with pytest.raises(AuthError):
        oauth.stores(a, "calendar")


def test_logout_removes_only_that_service(tmp_path, monkeypatch):
    a = _account(tmp_path, monkeypatch)
    monkeypatch.setattr(oauth.KeyringStore, "delete", lambda self: False)
    monkeypatch.setattr(oauth.KeyringStore, "available", lambda self: False)
    for svc in ("gmail", "drive"):
        oauth.stores(a, svc)[1].save("{}")
    assert oauth.find_token(a, "gmail") == str(tmp_path / "work" / "gmail.json")
    assert oauth.logout(a, "gmail") == [str(tmp_path / "work" / "gmail.json")]
    assert oauth.find_token(a, "gmail") is None
    assert oauth.find_token(a, "drive") is not None


def test_non_interactive_without_token_raises(tmp_path, monkeypatch):
    a = _account(tmp_path, monkeypatch)
    monkeypatch.setattr(oauth.KeyringStore, "available", lambda self: False)
    with pytest.raises(AuthError, match="google_api_login"):
        oauth.get_credentials(a, "gmail", interactive=False)
