"""管理 etc/google_api.yaml 中各帳號的登入狀態。

用法（在專案根目錄執行）：
  bin/google_api_login.py                     列出所有帳號與各服務的 token 位置（不連網路）
  bin/google_api_login.py rosa gmail          登入帳號 rosa 的 Gmail（已登入就只確認），並核對實際登入的信箱
  bin/google_api_login.py personal drive      登入帳號 personal 的 Drive
  bin/google_api_login.py rosa --logout       清除帳號 rosa 所有服務的 token
  bin/google_api_login.py rosa gmail --logout 只清除 Gmail 的 token
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 讓 src.google_api 可以 import（bin wrapper 只加了本目錄）
_HERE = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if not p or Path(p).resolve() != _HERE]
sys.path.insert(0, str(_HERE.parents[1]))

from src.google_api import ERRORS, accounts, oauth  # noqa: E402


def cmd_status(accts: dict[str, accounts.Account]) -> int:
    for a in accts.values():
        print(f"{a.name}  {a.email or '（未填 email）'}  token_store={a.token_store}  client_secret={a.client_secret}")
        for service in oauth.SERVICES:
            where = oauth.find_token(a, service)
            print(f"  {service:<6} {'已登入：' + where if where else '未登入'}")
    return 0


def cmd_login(acct: accounts.Account, service: str) -> int:
    from src.google_api.drive import Drive
    from src.google_api.gmail import Gmail

    creds = oauth.get_credentials(acct, service)
    client = Gmail(creds) if service == "gmail" else Drive.from_credentials(creds)
    actual = client.email().lower()
    print(f"實際登入的帳號：{actual}")
    if acct.email and actual != acct.email:
        print(
            f"⚠ 跟 etc/google_api.yaml 中帳號 {acct.name} 的 email（{acct.email}）不符！\n"
            f"  請執行 bin/google_api_login.py {acct.name} {service} --logout 後重新登入，選對帳號。",
            file=sys.stderr,
        )
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="管理 Google 帳號的登入狀態（etc/google_api.yaml）")
    ap.add_argument("account", nargs="?", help="帳號名稱；省略則列出所有帳號的登入狀態")
    ap.add_argument("service", nargs="?", choices=list(oauth.SERVICES), help="服務；--logout 時省略表示全部")
    ap.add_argument("--logout", action="store_true", help="清除 token（鑰匙圈與檔案都會清）")
    ap.add_argument("-c", "--config", type=Path, default=None, help="帳號設定檔（預設 etc/google_api.yaml）")
    args = ap.parse_args(argv)

    try:
        accts = accounts.load(args.config)
        if not args.account:
            return cmd_status(accts)
        acct = accounts.get(args.account, args.config)
        if args.logout:
            removed = [x for s in ([args.service] if args.service else oauth.SERVICES) for x in oauth.logout(acct, s)]
            for label in removed:
                print(f"已刪除：{label}")
            if not removed:
                print("沒有找到 token。")
            return 0
        if not args.service:
            ap.error("登入時要指定服務：gmail 或 drive")
        return cmd_login(acct, args.service)
    except ERRORS as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已中斷。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
