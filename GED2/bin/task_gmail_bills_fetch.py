#!/usr/bin/env python3
"""依 etc/task_gmail_bills.yaml 執行 bill_organizer run。"""

import argparse
import os
import sys
from pathlib import Path

# 不是用專案 .venv 的 Python 執行時（例如直接 ./bin/xxx.py 走到系統 python3），
# 改用 .venv/bin/python 重新執行，否則會缺 PyYAML 等套件
VENV_PYTHON = Path(__file__).resolve().parent.parent / ".venv/bin/python"
if VENV_PYTHON.exists() and Path(sys.prefix).resolve() != VENV_PYTHON.parent.parent.resolve():
    os.execv(VENV_PYTHON, [str(VENV_PYTHON), *sys.argv])

import yaml  # noqa: E402

DEFAULT_CONFIG_RELATIVE_PATH = Path("etc") / "task_gmail_bills.yaml"
BILLS_DIR = Path(__file__).resolve().parent.parent / "src" / "task_gmail_bills"
GLOBAL_OPTIONS = ("state", "out", "account")
# 已搬到 etc/google_api.yaml 的設定
MOVED_KEYS = {"client_secret", "token_store"}
ALLOWED_KEYS = set(GLOBAL_OPTIONS) | {"since", "dry_run"}


def load_config(config_path):
    with config_path.open("r", encoding="utf-8") as f:
        config = yaml.safe_load(f) or {}
    if not isinstance(config, dict):
        raise ValueError("設定檔最外層必須是 YAML mapping。")
    moved = set(config) & MOVED_KEYS
    if moved:
        raise ValueError(f"{', '.join(sorted(moved))} 已改到 etc/google_api.yaml 的帳號設定，請從這個檔案移除")
    unknown = set(config) - ALLOWED_KEYS
    if unknown:
        raise ValueError(f"不支援的設定項目：{', '.join(sorted(unknown))}")
    return config


def build_argv(config, list_only=False):
    argv = []
    for key in GLOBAL_OPTIONS:  # 全域參數必須放在子指令之前
        if config.get(key) is not None:
            argv += [f"--{key.replace('_', '-')}", str(config[key])]
    if list_only:  # 只列出帳單信：不下載、不改狀態
        argv.append("list")
        if config.get("since") is not None:
            argv += ["--since", str(config["since"])]
        return argv
    argv.append("run")
    if config.get("since") is not None:
        argv += ["--since", str(config["since"])]
    if config.get("dry_run"):
        argv.append("--dry-run")
    return argv


def main():
    default_config = Path.cwd() / DEFAULT_CONFIG_RELATIVE_PATH
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-c", "--config", type=Path, default=default_config,
                        help=f"設定檔路徑（預設：{default_config}）")
    parser.add_argument("--list", action="store_true",
                        help="只連線 Gmail 列出有哪些帳單信，不下載附件、不改狀態")
    args = parser.parse_args()
    try:
        config = load_config(args.config.expanduser().resolve())
    except (OSError, ValueError, yaml.YAMLError) as e:
        hint = "\n第一次使用請先複製範例：cp home/users/etc/task_gmail_bills.yaml etc/" if isinstance(e, FileNotFoundError) else ""
        parser.exit(2, f"設定檔錯誤：{e}{hint}\n")

    sys.path.insert(0, str(BILLS_DIR))
    from bill_organizer.cli import main as bill_main

    return bill_main(build_argv(config, args.list))


if __name__ == "__main__":
    sys.exit(main())
