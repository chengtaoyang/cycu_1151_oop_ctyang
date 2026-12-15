"""Google OAuth 登入與 token 存放（各任務共用）。

token 依「帳號 × 服務」分開存放：
  鑰匙圈：服務 google_api，帳號 <帳號名稱>/<gmail|drive>
  檔案：  ~/.config/google_api/<帳號名稱>/<gmail|drive>.json（權限 600）

同一份程式要能在 macOS 與 Linux（含 SSH 遠端、沒有桌面）上執行，所以：

token 存放位置（token_store）
  auto（預設）：依序判斷
    1. token 檔已存在 → 用檔案（之前在沒有鑰匙圈的環境登入過，沿用它，避免重複登入）
    2. 鑰匙圈可以使用 → 用鑰匙圈（macOS 鑰匙圈、已解鎖的 GNOME Keyring）
    3. 其他（鑰匙圈鎖住、沒有 backend，例如 SSH 連線）→ 用檔案
  keyring：強制用鑰匙圈，不能用就報錯
  file：強制用檔案（不在 repo 裡）
  讀與寫一定用同一個地方。

登入方式（只有沒有 token 或 token 失效時才需要）
  有桌面：自動開瀏覽器，Google 導回 localhost 的隨機 port。
  遠端／沒有桌面（有 SSH_CONNECTION，或 Linux 上沒有 DISPLAY）：不開瀏覽器，
    改用固定 port（預設 8765，可用環境變數 GOOGLE_OAUTH_PORT 改），
    請使用者在自己的電腦先開 SSH 通道：ssh -L 8765:localhost:8765 <這台主機>，
    再打開印出的網址；Google 導回 localhost:8765 時會經由通道回到這台主機。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from .accounts import TOKEN_STORE_MODES, Account

DEFAULT_REMOTE_PORT = 8765


class AuthError(RuntimeError):
    pass


# ---------------------------------------------------------------- token 存放


class KeyringStore:
    def __init__(self, service: str, user: str):
        self.service, self.user = service, user
        self.label = f"鑰匙圈（服務 {service}，帳號 {user}）"

    def available(self) -> bool:
        """實際讀一次看看；鎖住、沒有 backend、D-Bus 連不上都算不能用。"""
        try:
            import keyring

            keyring.get_password(self.service, self.user)
            return True
        except Exception:  # noqa: BLE001  各 backend 丟出的例外型別不一
            return False

    def load(self) -> str | None:
        import keyring

        try:
            return keyring.get_password(self.service, self.user)
        except Exception as exc:  # noqa: BLE001
            raise AuthError(f"無法讀取鑰匙圈：{exc}\n可在設定檔把 token_store 設為 file 改用檔案存放。") from exc

    def save(self, raw: str) -> None:
        import keyring

        try:
            keyring.set_password(self.service, self.user, raw)
        except Exception as exc:  # noqa: BLE001
            raise AuthError(f"無法寫入鑰匙圈：{exc}\n可在設定檔把 token_store 設為 file 改用檔案存放。") from exc

    def delete(self) -> bool:
        try:
            import keyring

            keyring.delete_password(self.service, self.user)
            return True
        except Exception:  # noqa: BLE001  沒有這筆、鑰匙圈不能用，都當作沒刪到
            return False


class FileStore:
    def __init__(self, path: Path):
        self.path = Path(path).expanduser()
        self.label = str(self.path)

    def load(self) -> str | None:
        try:
            return self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise AuthError(f"無法讀取 token 檔 {self.path}：{exc}") from exc

    def save(self, raw: str) -> None:
        """先寫暫存檔再換名，權限一開始就是 600，不會有短暫可被別人讀的時間。"""
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".token-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(raw)
                os.chmod(tmp, 0o600)
                os.replace(tmp, self.path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        except OSError as exc:
            raise AuthError(f"無法寫入 token 檔 {self.path}：{exc}") from exc

    def delete(self) -> bool:
        try:
            self.path.unlink()
            return True
        except FileNotFoundError:
            return False


def choose_store(mode: str | None, keyring_store: KeyringStore, file_store: FileStore):
    """依 token_store 設定決定這次用哪裡存 token。"""
    mode = (mode or "auto").strip().lower()
    if mode not in TOKEN_STORE_MODES:
        raise AuthError(f"token_store 只能是 {'、'.join(TOKEN_STORE_MODES)}：{mode!r}")
    if mode == "file":
        return file_store
    if mode == "keyring":
        if not keyring_store.available():
            raise AuthError(
                "鑰匙圈目前無法使用（可能被鎖住，或是在 SSH 連線中）。\n"
                "可把設定檔的 token_store 改為 auto 或 file。"
            )
        return keyring_store
    if file_store.path.exists():
        return file_store
    return keyring_store if keyring_store.available() else file_store


# ---------------------------------------------------------------- 登入


def is_remote_session(env: dict | None = None, platform: str | None = None) -> bool:
    """是否在遠端／沒有桌面的環境，瀏覽器無法在這台機器上開啟並導回 localhost。"""
    env = os.environ if env is None else env
    platform = platform or sys.platform
    if env.get("SSH_CONNECTION") or env.get("SSH_TTY"):
        return True
    if platform.startswith("linux") and not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
        return True
    return False


def remote_port(env: dict | None = None) -> int:
    env = os.environ if env is None else env
    raw = env.get("GOOGLE_OAUTH_PORT")
    if not raw:
        return DEFAULT_REMOTE_PORT
    try:
        port = int(raw)
    except ValueError:
        port = 0
    if not 1024 <= port <= 65535:
        raise AuthError(f"環境變數 GOOGLE_OAUTH_PORT 必須是 1024–65535 的整數：{raw!r}")
    return port


# 服務 → 申請的權限。token 依「帳號 × 服務」分開存，Gmail 任務拿不到 Drive 的讀寫權限。
SERVICES = {
    "gmail": ("Gmail（唯讀）", ["https://www.googleapis.com/auth/gmail.readonly"]),
    "drive": ("Google Drive（讀寫）", ["https://www.googleapis.com/auth/drive"]),
}
KEYRING_SERVICE = "google_api"


def _service(service: str) -> tuple[str, list[str]]:
    if service not in SERVICES:
        raise AuthError(f"不支援的服務：{service!r}（可用：{', '.join(SERVICES)}）")
    return SERVICES[service]


def stores(account: Account, service: str) -> tuple[KeyringStore, FileStore]:
    """這個帳號、這個服務的 token 可能存放的兩個位置。"""
    _service(service)
    return KeyringStore(KEYRING_SERVICE, f"{account.name}/{service}"), FileStore(account.token_dir / f"{service}.json")


def find_token(account: Account, service: str) -> str | None:
    """不登入、不更新，只回報 token 目前存在哪裡（給 google_api_login 列狀態用）。"""
    kr, fs = stores(account, service)
    if fs.path.exists():
        return fs.label
    if kr.available():
        try:
            if kr.load():
                return kr.label
        except AuthError:
            pass
    return None


def _parse(raw: str | None, scopes: list[str]):
    from google.oauth2.credentials import Credentials

    if not raw:
        return None
    try:
        creds = Credentials.from_authorized_user_info(json.loads(raw), scopes)
    except (ValueError, KeyError):
        return None
    # 權限範圍不符（例如舊 token 是別的 scope）就當作沒有，重新登入
    if creds.scopes and not set(scopes) <= set(creds.scopes):
        return None
    return creds


def _login(account: Account, service: str):
    from google_auth_oauthlib.flow import InstalledAppFlow

    label, scopes = _service(service)
    name = f"{label}，帳號 {account.name}" + (f"（{account.email}）" if account.email else "")
    if not account.client_secret.exists():
        raise AuthError(
            f"找不到 OAuth client 設定檔：{account.client_secret}\n"
            "請到 Google Cloud Console 建立「桌面應用程式」類型的 OAuth client、啟用要用的 API（Gmail／Drive），\n"
            "下載 JSON 存到這個位置；也可以在 etc/google_api.yaml 用 client_secret 指定別的位置（說明見 SETUP.md）。"
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(account.client_secret), scopes)
    extra = {"login_hint": account.email} if account.email else {}
    common = dict(prompt="consent", success_message="登入完成，可以關閉這個分頁並回到終端機。", **extra)

    if not is_remote_session():
        print(f"正在開啟瀏覽器登入 {name}…")
        return flow.run_local_server(
            port=0, authorization_prompt_message="若瀏覽器沒有自動開啟，請手動前往：{url}", **common
        )

    port = remote_port()
    print(
        f"偵測到遠端／沒有桌面的環境，改用 SSH 通道登入 {name}：\n"
        f"  1. 在你自己的電腦另開終端機執行（保持連線）：\n"
        f"       ssh -L {port}:localhost:{port} <使用者>@<這台主機>\n"
        f"  2. 在你自己的電腦用瀏覽器打開下面的網址並登入；完成後這裡會自動繼續。\n"
        f"  （port {port} 被占用時，可設定環境變數 GOOGLE_OAUTH_PORT 換一個）"
    )
    try:
        return flow.run_local_server(
            host="localhost", port=port, open_browser=False, authorization_prompt_message="\n{url}\n", **common
        )
    except OSError as exc:
        raise AuthError(f"無法在 port {port} 等待登入結果：{exc}\n可設定環境變數 GOOGLE_OAUTH_PORT 換一個 port。") from exc


def get_credentials(account: Account, service: str, interactive: bool = True):
    """取得這個帳號、這個服務的有效憑證；沒有 token 或已失效時才登入。

    interactive=False 時不登入，沒有可用 token 就報錯（給排程等無人值守的情況用）。
    """
    from google.auth.exceptions import RefreshError, TransportError
    from google.auth.transport.requests import Request

    _, scopes = _service(service)
    store = choose_store(account.token_store, *stores(account, service))
    print(f"帳號 {account.name}／{service}：token 在 {store.label}")
    creds = _parse(store.load(), scopes)
    if creds and creds.valid:
        return creds
    if creds and creds.refresh_token:
        try:
            creds.refresh(Request())
            store.save(creds.to_json())
            return creds
        except RefreshError:
            print("已存的登入已失效或被撤銷，需要重新登入。")
        except TransportError as exc:
            raise AuthError(f"無法連線到 Google 更新登入狀態：{exc}") from exc
    if not interactive:
        raise AuthError(f"帳號 {account.name} 尚未登入 {service}，請先執行 bin/google_api_login.py {account.name} {service}")
    creds = _login(account, service)
    store.save(creds.to_json())
    print(f"登入完成，token 已存到：{store.label}")
    return creds


def logout(account: Account, service: str) -> list[str]:
    """清除這個帳號、這個服務在鑰匙圈與 token 檔中的 token；回傳實際刪到的位置。"""
    return [s.label for s in stores(account, service) if s.delete()]
