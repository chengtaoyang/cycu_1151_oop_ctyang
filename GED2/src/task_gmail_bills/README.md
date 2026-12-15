# task_gmail_bills：處理指定帳號 Gmail 中的帳單

從 Gmail（`etc/task_gmail_bills.yaml` 的 `account` 指定的信箱）找出 AWS、Google Workspace、Google Cloud、GitHub、台灣連線的帳單，
下載 PDF（台灣連線改為擷取關貿發票頁存成 JSON），依規則命名、分月存放，並產生每月的 `bills.html` 與 `bills.csv`。
需求規格見 [spec.md](spec.md)。程式套件名稱是 `bill_organizer`。

## 首次設定

1. 安裝相依套件（需要 Python 3.11+ 與 poppler 的 `pdftotext`）：

   ```bash
   brew install poppler
   ```

   ```bash
   cd ~/CTNotebook && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   ```

2. 建立 OAuth client（只需做一次）：
   1. 到 Google Cloud Console，選 rosa.systems 組織下的專案。
   2. 「API 和服務」→「程式庫」→ 啟用 **Gmail API**。
   3. 「OAuth 同意畫面」→ 使用者類型選 **內部**（免 Google 審核）。
   4. 「憑證」→「建立憑證」→「OAuth 用戶端 ID」→ 應用程式類型選 **電腦版應用程式**。
   5. 下載 JSON，存成 `~/.config/google_api/client_secret.json`（這個檔不要放進 git）。

3. 在 `etc/google_api.yaml` 定義帳號，在 `etc/task_gmail_bills.yaml` 用 `account: <帳號名稱>` 指定要處理哪個信箱，然後登入（只申請 Gmail 唯讀權限）：

   ```bash
   bin/google_api_login.py <帳號名稱> gmail     # 在專案根目錄執行
   ```

   帳號、token 存放位置與遠端登入方式見根目錄 SETUP.md。

## 使用方式

日常用根目錄的一鍵程式 `bin/task_gmail_bills_fetch.py`（讀 `etc/task_gmail_bills.yaml`）即可。以下是直接呼叫模組的方式，請在**專案根目錄**執行（帳號設定讀 `etc/google_api.yaml`）：

第一次執行，指定從哪天開始找：

```bash
PYTHONPATH=src/task_gmail_bills .venv/bin/python -m bill_organizer --account work run --since 2026-10-12
```

之後直接執行，會從檢查點接續、只處理沒看過的信：

```bash
PYTHONPATH=src/task_gmail_bills .venv/bin/python -m bill_organizer --account work
```

| 指令 | 說明 |
|---|---|
| `run [--since YYYY-MM-DD] [--dry-run]` | 搜尋並整理新帳單；`--dry-run` 只列出會產生的檔案 |
| `report` | 依狀態檔重產所有月份的 `bills.html`／`bills.csv` |

登入／登出改用 `bin/google_api_login.py <帳號> gmail [--logout]`。

執行結束時會問「要把檢查點更新為 YYYY-MM-DD 嗎？」，回答 `y` 才更新；直接 Enter 或非互動執行都不更新。
有信處理失敗時，檢查點最多只會更新到失敗那封信的日期，下次執行會重試。

## 輸出

預設輸出到專案根目錄的 `var/task_gmail_bills/`（與 `var/headline` 相同，不進 git），可用 `--out` 改位置。

```
var/task_gmail_bills/
  2026-10/
    AWS_20261101_2885765613_USD25.44_帳戶522227377554_10月月結單.pdf
    GoogleWorkspace_20261031_5728509684_USD141.60_rosa.systems月結單.pdf
    GoogleCloud_20261031_5740331609_TWD29601_GCP帳戶0129CF-1B8ECE-06F300月結單.pdf
    bills.html  bills.csv
  2026-11/
    GitHub_20261106_ch_3UYsGbJFr6CCHwIi0JydPUB6_USD43.00_chengtaoyang訂閱.pdf
    台灣連線_20261101_HH32626200_TWD1050_LINE官方帳號@061wkcnj.json
    bills.html  bills.csv
```

- 檔名：`廠商_日期_發票編號（帳單編號）_金額_說明`。
- 資料夾：依帳單期間的月份（GitHub 依訂閱期間起始月份）；台灣連線依發票開立月份。
- Google Workspace／Cloud 只下載月結單；統一發票通知信一律略過。
- 狀態檔：`~/.config/task_gmail_bills/state.json`（檢查點、已處理的信、所有帳單紀錄）。

## 測試

```bash
.venv/bin/python -m pytest -q tests/task_gmail_bills   # 在 CTNotebook 根目錄執行
```

解析測試會拿真實帳單 PDF 比對檔名，預設讀 `var/task_gmail_bills/2026-10/`，也可用 `BILLS_SAMPLES=資料夾路徑` 指定；找不到 PDF 時相關測試會略過。

## 程式結構

| 檔案 | 用途 |
|---|---|
| `src/google_api/`（專案共用） | 帳號、登入與 token、Gmail API 唯讀包裝（`gmail.py`） |
| `bill_organizer/vendors/` | 各廠商辨識與解析（`aws.py`、`google.py`、`github.py`、`twconnect.py`） |
| `bill_organizer/processor.py` | 主流程：搜信、分類、存檔、去重 |
| `bill_organizer/report.py` | 每月 `bills.html`、`bills.csv` |
| `bill_organizer/state.py` | 檢查點與已處理紀錄 |
| `bill_organizer/cli.py` | 命令列介面 |
