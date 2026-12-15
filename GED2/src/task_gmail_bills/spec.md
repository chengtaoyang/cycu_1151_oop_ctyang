# 帳單整理程式 — 需求規格（spec）

版本 0.3・2026-11-20（新增 GitHub 收據；Google 只保留月結單）

## 1. 目標
自動從 Gmail 找出雲端服務帳單，下載或擷取帳單資料，依統一規則命名、分月存放，並產生 HTML 總覽與 CSV，取代目前手動搜信、下載、改檔名的流程。

## 2. 使用者
- 單一使用者：本人（楊承道），在自己的 Mac 上以命令列執行。
- 讀取的信箱：公司的 Google Workspace 帳號（例如 me@company.com）。個人 Gmail（例如 me@gmail.com）、todothere.com 等信箱的帳單需先轉寄到此信箱。

## 3. 功能清單（MVP）

### 3.1 Gmail 登入與認證
- 第一次執行開瀏覽器走 OAuth 登入，只申請 `gmail.readonly` 權限。
- 帳號與登入由專案共用的 `src/google_api/` 處理：`etc/task_gmail_bills.yaml` 的 `account` 指向 `etc/google_api.yaml` 中的帳號名稱。
- 取得的 refresh token 依「帳號 × 服務」存入鑰匙圈；鑰匙圈不能用時（Linux 經 SSH 執行等）改存 `~/.config/google_api/<帳號>/gmail.json`（權限 600），之後執行不需再登入。
- token 失效或被撤銷時，自動重新走登入流程。
- 登入／登出用 `bin/google_api_login.py <帳號> gmail [--logout]`。

### 3.2 掃描範圍與檢查點
- 預設從檢查點（上次處理到的日期）開始搜尋。
- `--since YYYY-MM-DD` 可指定開始日期，這次執行以指定日期為準。
- 用已處理的 Gmail message ID 紀錄去重，同一封信不會重複處理。
- 執行結束後顯示這次處理到的最新日期，**詢問使用者是否更新檢查點**；回答「否」或沒有回應就不更新。

### 3.3 廠商辨識與資料擷取
| 廠商 | 辨識依據（寄件者／主旨） | 資料來源 | 輸出 |
|---|---|---|---|
| AWS | invoicing@aws.com，或轉寄信主旨含「Amazon Web Services Invoice Available」 | PDF 附件 | PDF |
| Google Workspace | payments-noreply@google.com，主旨含「Google Workspace」：只取月結單，統一發票通知信略過 | PDF 附件 | PDF |
| Google Cloud | payments-noreply@google.com，主旨含「Google Cloud Platform」 | PDF 附件 | PDF |
| GitHub | noreply@github.com，或轉寄信主旨含「[GitHub] Payment Receipt」 | PDF 附件；方案明細取自信件內文 | PDF |
| 台灣連線 | b2ceci@ecimail1.tradevan.com.tw，主旨含「台灣連線股份有限公司電子發票開立通知」 | 信中的關貿發票連結頁 | JSON（不下載 PDF） |

- 從 PDF 文字擷取：日期、發票／帳單編號、幣別與金額、說明（網域、帳戶或方案）、帳單期間。
- 台灣連線：開啟信中的「發票連結」，從網頁擷取發票號碼、開立日期、金額、品項、Payer ID，存成 JSON。
- 同一張 PDF 以不同語言（中、英）重複寄送時，只保留一份。
- Google 的統一發票（雲端發票開立通知，主旨含「統一發票」或「(GUI)」）一律略過不下載。
- 主旨看似帳單但無法解析的信，列入「未處理」清單，不中斷執行。

### 3.4 命名規則
`廠商_日期_發票編號（帳單編號）_金額_說明.pdf`（台灣連線為 `.json`）

範例：
- `AWS_20261101_2885765613_USD25.44_帳戶522227377554_10月月結單.pdf`
- `GoogleWorkspace_20261031_5728509684_USD141.60_rosa.systems月結單.pdf`
- `GoogleCloud_20261031_5740331609_TWD29601_GCP帳戶0129CF-1B8ECE-06F300月結單.pdf`
- `GitHub_20261106_ch_3UYsGbJFr6CCHwIi0JydPUB6_USD43.00_chengtaoyang訂閱.pdf`（編號為 Transaction ID）
- `台灣連線_20261101_HH32626200_TWD<金額>_LINE官方帳號@061wkcnj.json`

規則：日期為 `YYYYMMDD`；金額為「幣別＋數字」，不加千分位；檔名中的 `/ : * ? " < > |` 一律換成 `-`。

### 3.5 檔案組織
- 依帳單月份分資料夾：`var/task_gmail_bills/YYYY-MM/`。
- 帳單月份以帳單期間為準（例如 10/1–10/31 用量放 `2026-10/`）；GitHub 以訂閱期間起始月份為準（例如 11/6–12/5 放 `2026-11/`）；沒有帳單期間的（例如台灣連線）以開立日期的月份為準。

### 3.6 彙整輸出
- 每個月份資料夾產生：
  - `bills.html`：依廠商分組的總覽，版型參考 bill-1.html；連結到本機檔案；列出缺件。
  - `bills.csv`：欄位為 廠商、日期、類型、編號、幣別、金額、說明、帳單期間、檔名、Gmail message ID，UTF-8 with BOM 編碼，Excel 可直接開啟。
- 執行結束時在終端機印出摘要：新增幾筆、各幣別合計、未處理的信。

## 4. 非目標（MVP 不做）
- 不登入多個 Gmail 帳號；不支援 Outlook 或其他信箱。
- 台灣連線 JSON 要記錄 `invoice_url`（發票下載連結）。連結只能下載一次，開發與測試時絕對不要開啟或下載。
- 不下載台灣連線的發票 PDF，也不做網頁自動點擊列印。
- 不登入 AWS Billing Console 下載稅務發票（AWS invoice 上註明非 VAT/GST 發票）。
- 不處理銀行信用卡帳單、中華電信等其他廠商。
- 不做排程或自動定時執行，也不做 GUI 或網頁服務。
- 不修改 Gmail（不標記、不移動、不刪信），不寄信。
- 不做匯率換算，也不做記帳軟體串接。

## 5. 技術限制
- 語言：Python 3.11 以上，在 macOS 上執行。
- Gmail 存取：使用 Gmail API（`google-api-python-client`、`google-auth-oauthlib`），只申請 `gmail.readonly` 權限。
- OAuth client：在 rosa.systems 所屬的 Google Cloud 專案建立「桌面應用程式」OAuth client，同意畫面設為「內部」，免 Google 審核。`client_secret.json` 不進 git。
- Token：預設用 `keyring` 存放於鑰匙圈；鑰匙圈不能用時改存 `~/.config/` 下權限 600 的檔案（可用 `token_store` 指定），一律不放在專案目錄內。
- PDF 解析：`pdfplumber` 或 `pdftotext`（系統已有 `/opt/homebrew/bin/pdftotext`）。
- 台灣連線頁面：用 `requests` + HTML 解析讀取；若頁面需 JavaScript 才能顯示內容，再評估改用 Playwright。
- 狀態檔（檢查點、已處理 message ID）存在本機，例如 `~/.config/task_gmail_bills/state.json`。
- 下載的附件與網頁內容一律視為不可信資料：只解析，不執行。

## 6. 驗收標準
1. 第一次執行會開瀏覽器登入；第二次執行不需登入即可完成。鑰匙圈或 `~/.config/google_api/<帳號>/gmail.json` 中可看到 token，專案目錄內沒有 token 檔。
2. 以 `--since 2026-10-12` 執行，在 `var/task_gmail_bills/2026-10/` 產出的 PDF 與這次手動整理的 5 個檔案相符：AWS 1 張、Workspace 月結單 3 張、GCP 1 張；不下載任何統一發票。檔名、日期、編號、金額都一致，且沒有重複檔。
3. 台灣連線 8 張發票（HH32752463、HH32626200、HH32626328、HH32662340、HH32711154、HH32710641、HH32715460、HH32716244）各產出一個 JSON，含發票號碼、開立日期、金額；且沒有下載任何 PDF。
4. `bills.csv` 用 Excel 開啟，中文不出現亂碼。`bills.html` 合計為 USD 302.87 ＋ TWD 29,601，另外列出台灣連線金額。
5. 程式詢問是否更新檢查點時回答「否」，檢查點不變；回答「是」才更新。不加參數再跑一次，不會重複下載或產生重複檔案。
6. 遇到無法解析的帳單信時，程式不中斷，並在摘要中列出該信的主旨與日期。
7. 執行期間 Gmail 中沒有任何信件被修改。
