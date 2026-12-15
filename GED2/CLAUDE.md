# CTNotebook 慣例

個人筆記本工作目錄：一鍵程式加上文件。總覽與一鍵程式清單見 [README.md](README.md)。

## 目錄分工（新增東西時照這個放）

- `bin/`：一鍵程式入口，**只放很薄的 wrapper**，用 `runpy` 執行 `src/` 裡的實作。
  - 檔名用 `<專案>_<動作>.py`，全部直接放在 `bin/`，不開子目錄。
  - 要有執行權限（`chmod +x`）。
  - 可以複製現有的 `bin/google_api_login.py` 當範本；開頭那段會在不是用 `.venv` 的 Python 執行時，自動改用 `.venv/bin/python` 重新執行，新的 wrapper 要保留。
- `src/<專案>/`：實作，一個主題一個子目錄；專案自己的說明寫在 `src/<專案>/README.md` 或 `spec.md`。
  - **任務專案**命名為 `task_<服務>_<用途>`，例如 `task_gmail_bills`（處理指定信箱的帳單）、`task_drive_sync`（同步指定帳號的 Drive 資料夾）。
    任務只做「對指定帳號做一件事」，設定檔用 `account: <帳號名稱>` 指定帳號；`bin/`、`etc/`、`var/`、`tests/` 一律沿用同一個名稱。
  - **共用層**不加 `task_` 前綴：`src/google_api/` 負責 Google 帳號、登入與 token、Gmail／Drive API（帳號清單在 `etc/google_api.yaml`）。
- `etc/`：本機實際使用的參數設定，命名為 `etc/<專案>.yaml` 或 `etc/<專案>/`，**整個不進 Git**（會有帳號 email、Drive 資料夾 ID 等）。
  - 範例檔放在 `home/users/etc/`（同名，**進 Git**），記錄格式與預設值；第一次使用時複製到 `etc/` 再修改。
  - 新增或修改設定項目時，同步更新 `home/users/etc/` 的範例；範例裡只用假值（`me@company.com`、`MyFolder`）。
  - 測試不讀 `etc/`，要驗證設定格式就讀 `home/users/etc/` 的範例。
  - 設定檔裡只放一般參數；密碼、API key、token、OAuth client 等機密一律放 `~/.config/<專案>/`（或環境變數），不放進 repo。
  - 使用者家目錄 `~/.config/` 要建立哪些檔案，記錄在 `home/users/.config/`（README 加 `.example` 假值範例，進 Git）；新增機密設定時同步更新。
- `var/<專案>/`：程式在本機讀寫的計算產出與暫存，**整個 `var/` 不進 Git、不同步**，沒有例外。
  - 撰寫中的文件可以在 `var/notebook_writing/` 處理，要保存或備份的成品移到 `home/ctyang/`。
- `tests/<專案>/`：測試，用 pytest。
- `data/`：小型輸入資料。大檔（影片、模型、超過約 10 MB 的檔案）不要放進 Git。
- `home/ctyang/`：重要文檔與成品區，包括 `Documents/`、週記、定稿報告、參考資料與技術筆記，**預設全部進 Git**。
  - 有資安或個資疑慮的才排除，逐一列進 `.gitignore`；目前有 `home/ctyang/money/`（個人財務資料）。
  - 程式執行時**不直接讀取**這裡的資料與文檔；程式要處理的文件放在 `var/<專案>/`。

## 程式約定

- 所有程式都以**專案根目錄為工作目錄**執行：用 `Path.cwd()` 找 `etc/` 和 `var/`，輸出目錄不存在就自動建立。
- 共用一個 `.venv`；新增套件時寫進根目錄的 `requirements.txt`，並註明是哪個專案用的。
  - 例外：`src/yolo_pictures/` 有自己的 `.venv`。
- 新增或改名一鍵程式時，同步更新 README.md 的「一鍵程式」表格。

## 常用指令

```bash
.venv/bin/python -m pytest -q          # 跑全部測試
```

## 注意

- 這個 repo 有推到 GitHub。密碼、帳號、個資、金鑰都不要 commit。
- `.gitignore` 原則：`var/`、`etc/`、`.venv/`、快取、大型媒體、有資安疑慮的文檔不進；其餘（`home/users/etc/` 範例、`home/ctyang/`）預設進。新增排除項目時在 `.gitignore` 註明原因。
- 文件與註解使用繁體中文。
