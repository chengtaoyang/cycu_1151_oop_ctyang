# GDE 打包與安裝規格（build-spec）草稿

版本 0.1 草稿・2026-12-06・狀態：待討論（第 11 節的未決事項確認後再定稿）

## 1. 目標

把這個專案打包成一個 Python package，讓 rosa.systems 研發團隊的成員可以在 **macOS、Ubuntu、Windows 11** 上，
只要有 Python 就能安裝與執行。

- 所有 rosa.systems 的工具都安裝在使用者家目錄下的 `rosa.systems/`，這是團隊工具的集合目錄。
- 這個專案的所有相關檔案都放在 `rosa.systems/GDE/` 底下。
- GDE 有自己獨立的 Python venv，不影響系統 Python，也不影響 `rosa.systems/` 底下的其他工具。

不在這次範圍內：圖形介面、自動更新、上架公開的 PyPI。

## 2. 名詞

| 名詞 | 意思 |
|---|---|
| **GDE** | 這個專案（Google 帳號層＋各個 `task_*` 任務）安裝後的名稱與目錄名 |
| **GDE_HOME** | GDE 的安裝目錄，預設 `~/rosa.systems/GDE` |
| **開發 repo** | 目前的 Git repo（CTNotebook／GED），開發與測試都在這裡進行 |
| **wheel** | `python -m build` 產生的安裝檔（`.whl`） |
| **安裝程式** | `install.py`：只用 Python 標準函式庫，負責建立目錄、venv、安裝 wheel |

## 3. 安裝後的目錄結構

`~` 在 macOS／Ubuntu 是 `/Users/<使用者>`／`/home/<使用者>`，在 Windows 是 `%USERPROFILE%`（`C:\Users\<使用者>`）。

```
~/rosa.systems/                    團隊工具集合目錄（各工具一個子目錄）
└── GDE/                           GDE_HOME：這個專案的所有檔案
    ├── .venv/                     GDE 專用的 Python venv（套件、指令都裝在這裡）
    ├── bin/                       使用者執行的指令（啟動器，見第 6 節）
    ├── etc/                       本機設定：google_api.yaml、task_*.yaml（安裝時從範例建立，升級時保留）
    ├── examples/                  設定範例（每次安裝或升級時更新，對應開發 repo 的 home/users/）
    │   ├── etc/
    │   └── .config/
    ├── var/                       任務產出：task_gmail_bills/、task_drive_sync/、task_drive_dump/…
    ├── install.json               已安裝的版本、安裝時間、使用的 Python
    └── README.md                  安裝後的使用說明（簡短，指向文件）
```

機密資料**不放在 GDE_HOME**，沿用現在的位置（理由見第 7 節）：

```
~/.config/google_api/client_secret.json      使用者自己建立
~/.config/google_api/<帳號>/<服務>.json       程式自動產生（鑰匙圈不能用時）
~/.config/task_gmail_bills/state.json         程式自動產生
```

### 3.1 升級與移除時保留什麼

| 目錄 | 安裝 | 升級 | 移除（預設） | 移除（`--purge`） |
|---|---|---|---|---|
| `.venv/` | 建立 | 重建 | 刪除 | 刪除 |
| `bin/`、`examples/`、`README.md` | 建立 | 覆蓋 | 刪除 | 刪除 |
| `etc/` | 從範例建立（已存在就不動） | **保留** | **保留** | 刪除 |
| `var/` | 建立空目錄 | **保留** | **保留** | 刪除（要再次確認，可能有大量下載內容） |
| `~/.config/…`（機密） | 不動 | 不動 | 不動 | 不動，只提示使用者自行處理 |

## 4. 系統需求

| 項目 | 需求 |
|---|---|
| 作業系統 | macOS 13 以上、Ubuntu 22.04 以上、Windows 11 |
| Python | **3.11 以上**（開發環境目前是 3.12）；Windows 用 python.org 安裝程式或 `winget install Python.Python.3.12` |
| 網路 | 安裝時需要連到套件來源下載相依套件 |
| 其他 | 不需要管理員權限，全部裝在使用者家目錄 |

外部程式：目前 `task_gmail_bills` 解析 PDF 需要 poppler 的 `pdftotext`，在 Windows 上很難安裝。
規劃改用純 Python 的 PDF 套件（見第 9 節），讓 GDE 除了 Python 之外不需要額外安裝任何東西。

## 5. Package 結構

### 5.1 名稱

| 項目 | 名稱 |
|---|---|
| 發行名稱（pip 用） | `rosa-gde` |
| 匯入名稱（import 用） | `gde` |
| wheel 檔名 | `rosa_gde-<版本>-py3-none-any.whl`（純 Python，三個平台共用同一個檔案） |
| 版本號 | `pyproject.toml` 的 `version`，格式 `年.月.序號`（例如 `2026.12.0`），或語意化版本，見第 11 節 |

### 5.2 程式碼搬遷：從 `src/<專案>` 改成正式套件

目前程式靠 `sys.path` 調整與 `runpy` 執行，打包後不能這樣做。改成一般的套件結構：

```
src/gde/                         （開發 repo 中的位置；採用 src layout）
├── __init__.py                  版本號
├── paths.py                     GDE_HOME、etc/、var/、~/.config 的位置（取代各處的 Path.cwd()）
├── cli.py                       指令入口（見第 6 節）
├── google_api/                  ← src/google_api/
├── task_gmail_bills/            ← src/task_gmail_bills/（bill_organizer 併入，不再自己改 sys.path）
├── task_drive_sync/             ← src/task_drive_sync/
├── task_drive_dump/             ← src/task_drive_dump/
└── data/examples/               ← home/users/etc/、home/users/.config/（打包進 wheel，安裝時複製到 examples/）
```

- 所有 `from src.xxx import` 改成 `from gde.xxx import`；刪除所有 `sys.path` 調整。
- `bin/*.py` 的 runpy wrapper 改由 `[project.scripts]` 產生的指令取代（見第 6 節）。
- 測試改成 `from gde...`；`tests/` 的子目錄結構不變。

### 5.3 `pyproject.toml`（草案）

```toml
[build-system]
requires = ["setuptools>=69"]
build-backend = "setuptools.build_meta"

[project]
name = "rosa-gde"
version = "2026.12.0"
description = "rosa.systems GDE：Google 帳號層與 Gmail／Drive 任務"
requires-python = ">=3.11"
dependencies = [
    "PyYAML>=6.0",
    "requests>=2.31",
    "google-api-python-client>=2.100",
    "google-auth-oauthlib>=1.2",
    "keyring>=25",
    "psutil>=5.9",          # 跨平台的程序檢查（取代 ps 指令）
    "filelock>=3.12",       # 跨平台的檔案鎖（取代 fcntl）
    "pdfplumber>=0.11",     # 取代 pdftotext（待驗證解析結果一致，見第 9 節）
]

[project.optional-dependencies]
dev = ["pytest>=8", "build"]

[project.scripts]
gde = "gde.cli:main"

[tool.setuptools.package-data]
gde = ["data/examples/**/*"]
```

## 6. 指令

### 6.1 一個主指令加子指令

安裝後只提供一個指令 `gde`，用子指令區分功能，命名沿用專案的 `<專案> <動作>` 慣例：

| 新指令 | 對應現在的 | 說明 |
|---|---|---|
| `gde google-api login [帳號] [服務]` | `bin/google_api_login.py` | 登入、登出、查看登入狀態 |
| `gde task-gmail-bills list` | `bin/task_gmail_bills_list.py` | 列出帳單信 |
| `gde task-gmail-bills fetch` | `bin/task_gmail_bills_fetch.py` | 下載並整理帳單 |
| `gde task-drive-sync list` | `bin/task_drive_sync_list.py` | 列出 Drive 資料夾 |
| `gde task-drive-sync run` | `bin/task_drive_sync_run.py` | 雙向同步 |
| `gde task-drive-sync delete` | `bin/task_drive_sync_delete.py` | 處理待刪除項目 |
| `gde task-drive-dump run` | `bin/task_drive_dump_run.py` | 整個 Drive 下載（預設背景執行） |
| `gde task-drive-dump kill` | `bin/task_drive_dump_kill.py` | 停止背景下載 |
| `gde init` | （新增） | 建立 `etc/`（從範例複製）、`~/.config/` 目錄，顯示下一步 |
| `gde doctor` | （新增） | 檢查 Python 版本、設定檔、OAuth client、登入狀態、可用的鑰匙圈 |
| `gde --version` | （新增） | 顯示版本與 GDE_HOME |

各子指令原本的參數（`--dry-run`、`--prune`、`-c` 等）全部保留。

### 6.2 讓使用者打得到 `gde`

`gde` 實際裝在 `GDE_HOME/.venv/bin/gde`（Windows：`.venv\Scripts\gde.exe`）。安裝程式另外在 `GDE_HOME/bin/` 放啟動器：

| 平台 | 啟動器 | 內容 |
|---|---|---|
| macOS／Ubuntu | `GDE_HOME/bin/gde` | shell script：設定 `GDE_HOME`、`PYTHONUTF8=1`，執行 venv 中的 `gde` |
| Windows | `GDE_HOME\bin\gde.cmd` | batch：同上；另外設定主控台為 UTF-8，避免中文輸出亂碼 |

安裝程式會**詢問**是否把 `GDE_HOME/bin` 加進 PATH（macOS／Ubuntu 改 `~/.zshrc`／`~/.bashrc`，Windows 改使用者環境變數），
不同意就只印出手動設定的方法。也可以用絕對路徑直接執行啟動器。

## 7. 執行時的路徑規則

取代目前「以專案根目錄為工作目錄、用 `Path.cwd()` 找 `etc/`、`var/`」的約定：

| 用途 | 決定方式（依序） |
|---|---|
| GDE_HOME | 環境變數 `GDE_HOME` → 預設 `~/rosa.systems/GDE` |
| 設定檔 | `-c` 參數 → `GDE_HOME/etc/<專案>.yaml` |
| 產出 | 設定檔裡的相對路徑一律以 **GDE_HOME** 為基準（例如 `var/task_drive_dump` → `GDE_HOME/var/task_drive_dump`） |
| 機密與 token | `~/.config/<專案>/`，三個平台相同 |

- 在開發 repo 裡開發時，設 `GDE_HOME=<repo 路徑>`，行為跟現在一樣（repo 的 `etc/`、`var/`）。
- 機密沿用 `~/.config/`：與現有文件、`home/users/.config/` 範例一致，也跟 GDE_HOME 分開，移除或重裝 GDE 不會刪到 token。
  Windows 上不使用 `%APPDATA%`，改由文件說明位置（見第 11 節未決事項 4）。
- 所有路徑都用 `pathlib` 組合，不寫死 `/`。

## 8. 建置與安裝流程

### 8.1 建置（開發者）

```bash
.venv/bin/python -m pytest -q                 # 測試通過才建置
.venv/bin/python -m build --wheel             # 產生 dist/rosa_gde-<版本>-py3-none-any.whl
```

- 發行物：wheel 加上 `install.py`。
- 發行管道見第 11 節未決事項 3（GitHub Release 附件或團隊共用資料夾）。
- 版本號每次發行都要遞增；`CHANGELOG.md` 記錄變更與需要使用者處理的事項（例如設定檔新增欄位）。

### 8.2 安裝（使用者）

```bash
python3 install.py rosa_gde-2026.12.0-py3-none-any.whl     # macOS／Ubuntu
py install.py rosa_gde-2026.12.0-py3-none-any.whl          # Windows
```

`install.py` 依序：

1. 確認 Python 版本 ≥ 3.11，否則顯示安裝 Python 的方法後結束。
2. 建立 `~/rosa.systems/GDE/`（可用 `--home` 改位置）。
3. 建立或重建 `GDE_HOME/.venv`（`python -m venv`），在 venv 中 `pip install` wheel。
4. 把套件內的範例複製到 `GDE_HOME/examples/`；`etc/` 中**沒有**的設定檔才從範例複製。
5. 建立 `var/`、`~/.config/google_api/`、`~/.config/task_gmail_bills/`（macOS／Ubuntu 權限設為 700）。
6. 建立 `GDE_HOME/bin/` 的啟動器，詢問是否加入 PATH。
7. 寫入 `install.json`，執行 `gde doctor`，印出下一步：放 `client_secret.json`、編輯 `etc/google_api.yaml`、登入。

升級：用新版 wheel 再執行一次 `install.py`（重建 venv、保留 `etc/` 與 `var/`；範例有新欄位時提示使用者比對）。
移除：`install.py --uninstall [--purge]`，行為見第 3.1 節。

### 8.3 從現在的開發 repo 搬到安裝版

`gde init --import <repo 路徑>`：把 repo 的 `etc/*.yaml` 複製到 `GDE_HOME/etc/`，
並詢問是否搬移 `var/` 底下的資料（`task_drive_sync`、`task_drive_dump` 的 state 檔記錄了**絕對路徑**，搬移時要一起改寫）。

## 9. 跨平台要處理的地方

以下是目前程式中只能在 macOS／Linux 運作、或在 Windows 上行為不同的地方，打包前必須處理：

| # | 位置 | 問題 | 處理方式 |
|---|---|---|---|
| 1 | `task_drive_sync/session.py`、`task_drive_dump/dumper.py` | `fcntl` 檔案鎖在 Windows 不存在 | 改用 `filelock` |
| 2 | `task_drive_dump/run.py` | 背景執行用 `start_new_session`；處理 `SIGHUP` | Windows 改用 `creationflags=DETACHED_PROCESS \| CREATE_NEW_PROCESS_GROUP`；`SIGHUP` 只在非 Windows 註冊 |
| 3 | `task_drive_dump/proc.py` | 用 `ps` 指令確認程序 | 改用 `psutil`（三個平台都能查命令列與狀態） |
| 4 | `task_drive_dump/kill.py` | 靠 `SIGTERM` 讓程式存好進度再結束；Windows 的終止無法被程式攔截 | 改成「停止要求檔」：kill 寫入 `run.stop`，下載迴圈每處理完一個檔案檢查一次，看到就存檔結束；逾時才強制終止 |
| 5 | `task_gmail_bills/bill_organizer/pdftext.py` | 依賴 poppler 的 `pdftotext`（路徑寫死 Homebrew） | 改用 `pdfplumber`；要先用 `var/task_gmail_bills/` 的真實帳單驗證解析結果跟現在一致 |
| 6 | `google_api/oauth.py`、`task_drive_sync/executor.py` | `chmod 600`、`0o444` 在 Windows 幾乎沒有作用 | 保留呼叫；文件說明 Windows 靠使用者設定檔資料夾的權限保護 token |
| 7 | `google_api/drive_local.py` `local_name()` | Windows 檔名不能有 `<>:"\|?*`、結尾的空白或句點，也不能用 `CON`、`NUL` 等保留名稱 | Windows 上把這些字元換成全形，保留名稱加底線；Drive 上的原名不變 |
| 8 | 同上 | Windows 路徑長度限制 260 字元 | 啟動器與文件說明開啟長路徑支援；超過時列為「略過」並在摘要中說明 |
| 9 | 所有輸出 | Windows 主控台預設 cp950，中文與 ✗、⚠ 符號可能亂碼 | 啟動器設定 `PYTHONUTF8=1` 並切換主控台為 UTF-8 |
| 10 | `google_api/oauth.py` `is_remote_session()` | 判斷「沒有桌面」只看 Linux 的 `DISPLAY` | Windows、macOS 本機一律視為有桌面；經 SSH 連入時依 `SSH_CONNECTION` 判斷（Windows OpenSSH 也會設定） |
| 11 | 所有入口 | `sys.path` 調整、`runpy` | 改成套件匯入（第 5.2 節） |

鑰匙圈：`keyring` 在 macOS 用「鑰匙圈」、Windows 用「認證管理員」、Linux 用 Secret Service，不能用時沿用現有的檔案存放邏輯，不需要改。

## 10. 測試與驗收

### 10.1 自動測試

- 在 GitHub Actions 用 `ubuntu-latest`、`macos-latest`、`windows-latest` × Python 3.11、3.12 跑 `pytest`。
- 新增測試：GDE_HOME 路徑解析、Windows 檔名轉換、停止要求檔、`install.py` 在暫存目錄中安裝、升級、移除。
- 每次發行前在三個平台各從 wheel 安裝一次，執行 `gde doctor`。

### 10.2 驗收標準

1. 在三個平台上，只要有 Python 3.11 以上，執行 `install.py` 就能完成安裝，不需要管理員權限，也不需要額外安裝其他程式。
2. 安裝後 `~/rosa.systems/GDE/` 的結構符合第 3 節；`.venv` 是 GDE 獨立的，系統 Python 沒有多裝任何套件。
3. `gde doctor` 在新安裝的環境中正確列出還缺哪些設定（`client_secret.json`、帳號、登入）。
4. 依文件設定好之後，每個子指令在三個平台都能執行；`gde task-drive-dump run` 能在背景執行，`kill` 後再執行會從中斷處繼續。
5. 升級後 `etc/`、`var/`、token 都還在，不需要重新登入。
6. `install.py --uninstall` 後，GDE_HOME 只剩 `etc/` 與 `var/`；`--purge` 後 GDE_HOME 整個不見；`~/.config/` 不受影響。
7. 從開發 repo 用 `gde init --import` 搬過來後，`task_drive_sync` 與 `task_drive_dump` 不會因為路徑改變而要求重新下載。

## 11. 未決事項（定稿前要決定）

1. **目錄名稱 GDE 與 repo 名稱 GED**：需求寫的是 `rosa.systems/GDE`，開發 repo 目錄目前叫 `GED`。是同一個名稱打錯，還是安裝名稱刻意不同？
2. **指令形式**：採用一個 `gde` 主指令加子指令（本草稿的提案），還是每個功能各一個指令（例如 `gde-task-drive-dump-run`）？
3. **發行管道**：GitHub Release（repo 目前推到 GitHub，要確認是不是私有 repo）、團隊共用資料夾，或私有的套件伺服器？
4. **Windows 上的機密位置**：沿用 `%USERPROFILE%\.config\`（本草稿的提案，三平台一致），還是改用 Windows 慣用的 `%APPDATA%\rosa.systems\`？
5. **`rosa.systems/` 層級要不要有共用的東西**：例如共用的 `rosa.systems/bin/` 讓所有團隊工具只加一次 PATH，或共用的安裝程式管理多個工具。本草稿只處理 GDE 自己。
6. **版本號格式**：日期式（`2026.12.0`）或語意化版本（`0.1.0`）。
7. **開發 repo 的慣例要不要跟著改**：CLAUDE.md 目前規定 `bin/` 放 runpy wrapper、程式以專案根目錄為工作目錄；打包後這兩條要改成「入口在 `gde.cli`、路徑依 GDE_HOME」。
8. **`task_gmail_bills` 的 PDF 解析改用 pdfplumber**：需要先驗證結果一致；如果差異太大，替代方案是 Windows 上該任務暫時不支援。
