# 機密與設定：放哪裡、什麼格式

這個專案分成兩層：

- **Google 帳號層**（`src/google_api/`，設定 `etc/google_api.yaml`）：定義有哪些 Google 帳號，負責登入、token、Gmail／Drive 的 API。
- **任務層**：每個任務在自己的設定檔用 `account: <帳號名稱>` 指定要用哪個帳號。
  - `task_gmail_bills`（帳單處理）：`etc/task_gmail_bills.yaml` → 處理哪個帳號的 **Gmail**
  - `task_drive_sync`（資料夾同步）：`etc/task_drive_sync.yaml` → 同步哪個帳號的 **Drive**
  - `task_drive_dump`（整個 Drive 下載）：`etc/task_drive_dump.yaml` → 下載哪個帳號的 **Drive**

需要三類東西：**設定檔**（一般參數）、**Google OAuth client**（程式向 Google 表明身分用）、
**登入 token**（程式自動產生）。機密一律放在**專案目錄之外**，絕對不要放進專案、不要 commit，也不要貼到聊天或信件。

## 總覽

| 項目 | 放哪裡 | 誰建立 | 用在哪 |
|---|---|---|---|
| 帳號設定 | 專案的 `etc/google_api.yaml`（**不進 Git**） | 從 `home/users/etc/` 複製範例後編輯 | 所有任務 |
| 任務設定 | 專案的 `etc/task_gmail_bills.yaml`、`etc/task_drive_sync.yaml`、`etc/task_drive_dump.yaml`（**不進 Git**） | 從 `home/users/etc/` 複製範例後編輯 | 各自的一鍵程式 |
| OAuth client | `~/.config/google_api/client_secret.json`（可在 `etc/google_api.yaml` 依帳號另外指定） | 你到 Google Cloud 建立並下載 | 所有帳號 |
| 登入 token | 依「帳號 × 服務」分開：鑰匙圈（服務 `google_api`，帳號 `<帳號名稱>/gmail`、`<帳號名稱>/drive`）或 `~/.config/google_api/<帳號名稱>/<gmail\|drive>.json`，見下方「token 存放位置」 | **程式自動產生** | Gmail token 只有**唯讀**權限；Drive token 有**讀寫**權限 |
| bills 狀態檔 | `~/.config/task_gmail_bills/state.json` | **程式自動產生** | 記錄檢查點與已處理的信 |
| Drive 同步狀態 | 專案的 `var/task_drive_sync/.state/<組名>.json` | **程式自動產生** | 上次同步時兩邊的快照 |

- 第一次使用請先複製設定範例（`etc/` 不進 Git，範例在 `home/users/etc/`，進 Git）：
  ```bash
  mkdir -p etc && cp -n home/users/etc/*.yaml etc/
  ```
- 建立放機密的資料夾並收緊權限（家目錄要有哪些檔案，見 `home/users/.config/README.md`）：
  ```bash
  mkdir -p ~/.config/google_api ~/.config/task_gmail_bills
  chmod 700 ~/.config/google_api ~/.config/task_gmail_bills
  ```
- **不要複製別人的 `state.json`、token 或 `var/task_drive_sync/.state/`**：它們屬於原作者的信箱與 Drive，對你沒有意義，還會讓程式以為信已經處理過，或把你的資料夾當成別人的。
- 這個包**不含**任何密碼、token、`client_secret.json`、`state.json`。

---

## 1. Google OAuth client（所有帳號可共用一份）

這是程式向 Google 申請權限時用的身分檔。**每個人都要用自己的 Google Cloud 專案建立一份**。

### 建立步驟

1. 到 <https://console.cloud.google.com/>，建立（或選一個）專案。
2. 「API 和服務」→「程式庫」→ 搜尋並啟用 **Gmail API** 與 **Google Drive API**（兩個都要）。
3. 「OAuth 同意畫面」：
   - 帳號屬於 Google Workspace 組織時，使用者類型可選**內部**（免審核，只有組織內帳號能登入）。
   - 要登入一般 `@gmail.com` 帳號時，使用者類型選**外部**，狀態維持「測試中」，並在「測試使用者」加入你的 Gmail。
     （測試中的 token 約 7 天會過期，過期後程式會自動開瀏覽器請你重新登入。）
4. 「憑證」→「建立憑證」→「OAuth 用戶端 ID」→ 應用程式類型選**電腦版應用程式**（Desktop app）。
5. 按「下載 JSON」，存成：
   ```bash
   mv ~/Downloads/client_secret_*.json ~/.config/google_api/client_secret.json
   chmod 600 ~/.config/google_api/client_secret.json
   ```
   不同帳號要用不同的 OAuth client（例如公司帳號用公司的 Cloud 專案）時，在 `etc/google_api.yaml` 該帳號底下填 `client_secret`。

### 檔案格式

最外層一定是 `"installed"`（電腦版應用程式）。範例如下（**全部是假值**，請直接用你下載的檔案，不要手打）：

```json
{
  "installed": {
    "client_id": "YOUR_CLIENT_ID.apps.googleusercontent.com",
    "project_id": "my-bills-project",
    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
    "token_uri": "https://oauth2.googleapis.com/token",
    "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
    "client_secret": "YOUR_CLIENT_SECRET",
    "redirect_uris": ["http://localhost"]
  }
}
```

同樣的範例也放在 `home/users/.config/google_api/client_secret.json.example`，只是格式參考，**不能直接用**。
家目錄 `~/.config/` 底下要建立哪些東西、哪些是程式自動產生，整理在 `home/users/.config/README.md`。
如果檔案最外層是 `"web"` 而不是 `"installed"`，表示建立時選錯了應用程式類型，請重建為「電腦版應用程式」。

---

## 2. 帳號設定與登入（產生 token）

### 定義帳號：`etc/google_api.yaml`

```yaml
client_secret: ~/.config/google_api/client_secret.json   # 預設的 OAuth client
token_store: auto                                        # token 存放位置，見下方
accounts:
  work:                        # 帳號名稱：英數字、- 和 _，任務設定檔用這個名稱
    email: me@company.com      # 可省略；登入畫面預先帶入，登入後核對有沒有選錯帳號
  personal:
    email:
```

> `etc/` 不進 Git，所以可以放真實信箱；`home/users/etc/` 的範例只用假值。

### 登入：`bin/google_api_login.py`

每個帳號要用哪個服務，就登入那個服務一次（Gmail 與 Drive 的 token 分開，權限也分開）：

```bash
bin/google_api_login.py                       # 列出所有帳號與 gmail／drive 的登入狀態（不連網路）
bin/google_api_login.py work gmail            # 登入 work 的 Gmail（只申請唯讀）
bin/google_api_login.py personal drive        # 登入 personal 的 Drive（申請完整讀寫，才能存取既有資料夾）
bin/google_api_login.py work --logout         # 清除 work 所有服務的 token
bin/google_api_login.py work gmail --logout   # 只清除 Gmail
```

登入完成後會印出**實際登入的帳號**；跟 `email` 不符時會警告，請 `--logout` 後重新登入並選對帳號。
任務程式在沒有 token 時也會自動走登入流程，但建議先用這支確認帳號沒選錯。

### token 存放位置（macOS 與 Linux 通用）

由 `etc/google_api.yaml` 的 `token_store` 決定（可依帳號另外指定），預設 `auto`（邏輯在 `src/google_api/oauth.py`）：

| `token_store` | 行為 |
|---|---|
| `auto`（預設） | token 檔已存在就用檔案；否則鑰匙圈能用就用鑰匙圈（macOS、已解鎖的 GNOME Keyring）；都不行（例如 SSH 連線時鑰匙圈鎖住）就存成檔案 |
| `keyring` | 只用鑰匙圈，不能用就報錯 |
| `file` | 只用檔案：`~/.config/google_api/<帳號名稱>/<gmail\|drive>.json`（權限 600） |

每次執行會印出這次用的位置（`帳號 work／gmail：token 在 …`）。token 檔沒有加密，只靠檔案權限保護，所以一定放在專案目錄之外。
每台機器各自登入一次，**不要在機器之間複製 token**。`logout` 會同時清除鑰匙圈與 token 檔。

### 在遠端主機（SSH、沒有桌面）登入

偵測到 SSH 連線（或 Linux 上沒有 `DISPLAY`）時，程式不開瀏覽器，改等在固定的 port 8765：

1. 在**你自己的電腦**另開終端機，建立通道並保持連線：
   ```bash
   ssh -L 8765:localhost:8765 <使用者>@<遠端主機>
   ```
2. 在遠端執行程式，把印出的網址貼到**你自己的電腦**的瀏覽器登入。
   Google 會導回 `localhost:8765`，經由通道回到遠端主機，程式就會繼續。

port 被占用時，設定環境變數換一個，例如 `GOOGLE_OAUTH_PORT=8790 bin/google_api_login.py work gmail`（通道的 port 也要一起改）。

---

## 3. 任務設定檔（`etc/`）

從 `home/users/etc/` 複製到 `etc/` 後修改，欄位都有註解。`etc/` 不進 Git，但仍然**只放一般參數，不放密碼**（機密放 `~/.config/`）。
新增或修改設定項目時，記得同步更新 `home/users/etc/` 的範例。

| 檔案 | 用在 | 重要欄位 |
|---|---|---|
| `etc/task_gmail_bills.yaml` | `bin/task_gmail_bills_*.py` | `account`（處理哪個帳號的 Gmail）、`since`（從哪天開始找）、`out`（預設 `var/task_gmail_bills`）、`dry_run` |
| `etc/task_drive_sync.yaml` | `bin/task_drive_sync_*.py` | `account`（同步哪個帳號的 Drive）、`pairs`（要同步哪些資料夾）、`local_root`、`exclude`、`max_file_size_mb` |
| `etc/task_drive_dump.yaml` | `bin/task_drive_dump_run.py` | `account`（下載哪個帳號的 Drive）、`drive_path`／`drive_id`（不填＝整個我的雲端硬碟）、`name`、`max_file_size_mb` |

- `account` 填的是 `etc/google_api.yaml` 裡的**帳號名稱**（例如 `work`），不是 email。
- bills 的狀態檔（已處理的信、檢查點）屬於一個信箱；換 `account` 時請一併換 `state`，以免混在一起。
- `etc/task_drive_sync.yaml` 的 `pairs` 是範例資料夾 `MyFolder`，請改成你自己的：
  1. `bin/task_drive_sync_list.py` 列出「我的雲端硬碟」第一層的資料夾與 ID；`bin/task_drive_sync_list.py 工作/B -r` 可遞迴列出某個資料夾。
  2. 把路徑填進 `drive_path`；建議也把 ID 填進 `drive_id`，這樣 Drive 上的資料夾改名或搬家也不會斷。
  3. `bin/task_drive_sync_list.py --pairs` 確認每一組都找得到。
- 格式是 YAML：字串可不加引號，日期寫成 `2026-11-01`。欄位設為 `null` 或整行刪掉，就用程式內建預設值。

---

## 4. 檢查清單

首次設定完，依序確認：

1. `ls -l ~/.config/google_api/client_secret.json`：檔案存在，權限是 `-rw-------`。
2. Google Cloud 專案已啟用 Gmail API 與 Google Drive API。
3. `etc/google_api.yaml` 定義好帳號，`bin/google_api_login.py <帳號> gmail`／`drive` 登入，印出的帳號正確。
4. task_gmail_bills：`etc/task_gmail_bills.yaml` 的 `account` 指向正確帳號，`bin/task_gmail_bills_list.py` 能列出帳單信（只列出，不下載）。
5. 確認無誤後，把 `etc/task_gmail_bills.yaml` 的 `dry_run` 改成 `false`，執行 `bin/task_gmail_bills_fetch.py`。
6. task_drive_sync：`etc/task_drive_sync.yaml` 的 `account` 指向正確帳號，`bin/task_drive_sync_list.py --pairs` 每一組都找得到。
7. 第一次同步前先跑 `bin/task_drive_sync_run.py --dry-run`，看過清單再正式執行 `bin/task_drive_sync_run.py`。
8. task_drive_dump：先跑 `bin/task_drive_dump_run.py --dry-run` 看要下載多少，再正式執行（預設在背景執行，`bin/task_drive_dump_kill.py` 可中途停止）。

## 5. 安全提醒

- **絕對不要 commit 或外傳**：`client_secret.json`、token、`state.json`、`var/task_drive_sync/`、`var/task_drive_dump/`（裡面是你 Drive 的內容）。
- Drive token 有完整讀寫權限；不用時可以 `bin/google_api_login.py <帳號> drive --logout` 清除。
- 同步程式不會刪除任何一邊的檔案；刪除只在 `bin/task_drive_sync_delete.py` 中經你確認後才會執行。雲端刪除的檔案在 Drive 垃圾桶，本地刪除的檔案在 `var/task_drive_sync/.trash/`。
- 若 client secret 不慎外洩：到 Google Cloud Console 刪除該 OAuth client 並重建，
  再到 <https://myaccount.google.com/permissions> 撤銷這個應用程式的存取權。
