# CTNotebook：Google 帳號層＋指定任務

由 CTNotebook 的 `bin/pack_bills_drive.py` 打包（20261205）。

- **task_gmail_bills**（任務）：從指定帳號的 Gmail 找出 AWS、Google Workspace／Cloud、GitHub、台灣連線的帳單，下載後依規則命名、分月存放，並產生 `bills.html`／`bills.csv`。
- **task_drive_sync**（任務）：把指定帳號 Google Drive 上的資料夾跟本地 `var/task_drive_sync/<組名>/` 一對一雙向同步。同步時不刪任何檔案，刪除另外逐一詢問。
- **task_drive_dump**（任務）：把指定帳號的「我的雲端硬碟」整個下載到本地 `var/task_drive_dump/<name>/`，以雲端為準覆蓋本地（本地被覆蓋的版本搬到 `.trash`）。

## 先看這份：[SETUP.md](SETUP.md)

OAuth client、token 放在哪裡、格式是什麼，都寫在 `SETUP.md`。範例都在 `home/users/`：
`home/users/etc/` 是專案 `etc/` 的一般設定範例，`home/users/.config/` 是**每位使用者家目錄 `~/.config/`** 要建立的機密設定範例（見其中的 README）。
**這個包不含任何密碼或 token，你需要用自己的 Google 帳號重新設定。**

## 開始

```bash
unzip bills_service_google_drive_20261205.zip -d my_project && cd my_project
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
brew install poppler          # task_gmail_bills 解析 PDF 需要 pdftotext
```

接著依 `SETUP.md`：先 `cp -n home/users/etc/*.yaml etc/` 複製設定範例（`etc/` 不進 Git），建立 `client_secret.json`、在 `etc/google_api.yaml` 定義帳號並登入，再修改任務設定：task_gmail_bills 與 task_drive_sync 都要用 `account` 指定帳號，task_drive_sync 還要改 `pairs`。

所有程式都**以這個專案根目錄為工作目錄**執行：設定讀 `etc/`，輸出寫 `var/`（自動建立）。

`bin/` 的一鍵程式可以直接 `./bin/xxx.py` 執行：若不是用 `.venv` 的 Python 啟動，會自動改用 `.venv/bin/python` 重新執行（所以要先建好 `.venv`）。

## 一鍵程式

| 指令 | 做什麼 | 設定 | 產出 |
|---|---|---|---|
| `bin/package_clean_apple.sh [--dry-run] [--yes]` | 清除專案中的 AppleDouble `._*` 與 Finder `.DS_Store` 檔案；預設會先詢問確認 | 無 | 專案內檔案 |
| `bin/google_api_login.py [帳號] [gmail\|drive]` | 列出各帳號登入狀態；登入或 `--logout` 某帳號的 Gmail／Drive | `etc/google_api.yaml` | 終端機、`~/.config/google_api/` |
| `bin/task_gmail_bills_list.py` | 只列出 Gmail 的帳單信，不下載也不改狀態（建議先跑這個確認設定） | `etc/task_gmail_bills.yaml` | 終端機 |
| `bin/task_gmail_bills_fetch.py` | 下載並整理帳單 | `etc/task_gmail_bills.yaml` | `var/task_gmail_bills/<年-月>/` |
| `bin/task_drive_sync_list.py [路徑] [-r]` | 列出 Drive 資料夾與 ID（唯讀），協助填設定檔；`--pairs` 檢查每一組 | `etc/task_drive_sync.yaml` | 終端機 |
| `bin/task_drive_sync_run.py` | 雙向同步；`--dry-run` 預覽、`--only <組名>`、`--direction pull\|push` | `etc/task_drive_sync.yaml` | `var/task_drive_sync/<組名>/` |
| `bin/task_drive_sync_delete.py` | 處理同步時列出的「待處理刪除」，一定會詢問 | `etc/task_drive_sync.yaml` | `var/task_drive_sync/.trash/` |
| `bin/task_drive_dump_run.py` | 整個 Drive 下載到本地，以雲端為準覆蓋。**預設在背景執行**（同 nohup）並記下 pid，已在執行就只顯示 pid；`--dry-run` 預覽、`--foreground` 前景執行、`--prune` 把雲端沒有的本地檔搬到 `.trash` | `etc/task_drive_dump.yaml` | `var/task_drive_dump/<name>/`、`logs/` |
| `bin/task_drive_dump_kill.py` | 停止背景下載：存好進度再結束，下次從中斷處繼續；`--force` 強制終止 | `etc/task_drive_dump.yaml` | 終端機 |

每個指令都可加 `--help`。詳細說明與規格：`src/google_api/README.md`、`src/task_gmail_bills/README.md`、`src/task_gmail_bills/spec.md`、`src/task_drive_sync/README.md`、`src/task_drive_dump/README.md`、`src/task_drive_sync/spec.md`。

## 內容

| 路徑 | 說明 |
|---|---|
| `bin/` | 一鍵程式入口 |
| `src/google_api/` | Google 帳號層：帳號、登入與 token、Gmail／Drive API 包裝（各任務共用） |
| `src/task_gmail_bills/`、`src/task_drive_sync/`、`src/task_drive_dump/` | 任務：帳單處理、Drive 資料夾同步、整個 Drive 下載；實作與各自的說明、規格 |
| `etc/` | 本機實際設定（**不進 Git**）；第一次使用時從 `home/users/etc/` 複製 |
| `home/users/etc/` | 設定檔**範例**（進 Git，只用假值） |
| `home/users/.config/` | 使用者家目錄 `~/.config/` 要建立哪些檔案的說明與範例（`client_secret.json` 格式，假值） |
| `tests/` | 測試（見下方） |
| `pyproject.toml` | pytest 設定（`pythonpath = ["."]`，讓 `src.task_drive_sync` 可以 import） |

## 附帶的資料（`var/`）

包內的 `var/task_gmail_bills/` 是原作者已整理好的服務帳單，可以直接對照，也讓 `tests/task_gmail_bills` 的解析測試有真實 PDF 可比對：

| 路徑 | 內容 |
|---|---|
| `var/task_gmail_bills/<年-月>/` | AWS、Google、GitHub、台灣連線的帳單 PDF／JSON，與每月 `bills.html`、`bills.csv` |

> 帳單含公司帳務資訊，請妥善保管，不要上傳到公開的地方。
> **不含 `var/task_drive_sync/`**：那是原作者 Drive 的同步內容與同步狀態，對你沒有意義；你第一次同步時會自己產生。

## 測試

```bash
.venv/bin/python -m pytest -q
```

- task_drive_sync、task_drive_dump 的測試用記憶體中的假 Drive，不需要網路，也不需要登入。
- task_gmail_bills 的解析測試會拿真實帳單 PDF 比對檔名，預設讀 `var/task_gmail_bills/2026-10/`；找不到 PDF 時相關測試會略過。
