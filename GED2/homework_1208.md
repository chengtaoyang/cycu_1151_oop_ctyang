# Google Drive 練習作業

這份作業使用老師提供的 GED 程式，練習以自己的 Google 帳號連接 Google Drive，並同步電腦與雲端硬碟中的指定資料夾。

## 作業目標

1. 設定自己的 Google OAuth 憑證，讓 GED 可以連接自己的 Google Drive。
2. 列出自己 Google Drive 中的檔案。
3. 設定並完成電腦資料夾與 Google Drive 指定資料夾的同步。

## 開始前：設定 Google OAuth 憑證

每位同學都要使用自己的 Google 帳號和 Google Cloud 專案建立 OAuth 憑證。請勿共用或傳送自己的憑證、登入 token。

### 1. 建立 Google Cloud 專案

1. 前往 <https://console.cloud.google.com/>，使用要連接 Drive 的 Google 帳號登入。
2. 若是第一次使用，依畫面同意服務條款。
3. 建立一個新專案，或選擇一個自己可使用的專案。
4. **不要按「免費試用」、「啟用免費試用」或「開始使用 $300 抵免額」**。本作業使用的 API 不需要帳單帳戶或信用卡。

### 2. 啟用 API

在 Google Cloud Console 開啟「API 和服務」→「程式庫」，搜尋並啟用：

- Google Drive API
- Gmail API

完成後，可在「已啟用的 API 和服務」確認兩者都已列出。

### 3. 設定 OAuth 同意畫面

在「API 和服務」→「OAuth 同意畫面」完成設定：

1. 填寫應用程式名稱、支援電子郵件和聯絡電子郵件。
2. 一般個人 Gmail 帳號請選「外部」（External）；只有 Google Workspace 組織帳號才可選「內部」（Internal）。
3. 將發布狀態維持在「測試中」（Testing），不要發布應用程式。
4. 在「測試使用者」（Test users）加入要用來登入的 Gmail 帳號。

若使用多個 Google 帳號，請將每個要登入的帳號都加入測試使用者。未加入的帳號可能會在登入時看到「存取權遭拒」或 `access_denied`。

### 4. 建立並保存憑證

1. 開啟「憑證」（Credentials）→「建立憑證」→「OAuth 用戶端 ID」（OAuth client ID）。
2. 應用程式類型選「電腦版應用程式」（Desktop app），不要選「網頁應用程式」。
3. 建立後立即下載 JSON 檔。
4. 將下載的檔案放到 `~/.config/google_api/`，並命名為 `client_secret.json`：

   ```bash
   mkdir -p ~/.config/google_api
   chmod 700 ~/.config/google_api
   mv ~/Downloads/client_secret_*.json ~/.config/google_api/client_secret.json
   chmod 600 ~/.config/google_api/client_secret.json
   ```

憑證檔最外層應為 `"installed"`。請勿使用範例中的假資料，也不要把真正的憑證檔放進作業提交內容或傳給他人。

### 5. 設定帳號並登入

在 GED 專案根目錄建立 `etc/`。依照 [SETUP.md](SETUP.md)「帳號設定與登入」的範例建立 `etc/google_api.yaml`，填入自己的帳號名稱和 Gmail 地址；再複製 Drive 同步設定範例：

```bash
mkdir -p etc
cp -n home/users/etc/task_drive_sync.yaml etc/
```

之後依 `etc/google_api.yaml` 中設定的帳號名稱登入 Drive：

```bash
bin/google_api_login.py <帳號名稱> drive
```

例如帳號名稱是 `personal`，就執行：

```bash
bin/google_api_login.py personal drive
```

登入後確認程式顯示的 Google 帳號正確。測試中的應用程式，其登入 token 約 7 天可能需要重新授權；這是正常情況。

## 作業一：連接自己的 Google Drive 並列出檔案

1. 完成前面的 OAuth 憑證、帳號設定與 Drive 登入。
2. 使用老師提供的 GED 範例程式連接自己的 Google Drive。
3. 執行範例，列印自己 Drive 中的檔案清單。
4. 確認列出的內容屬於自己登入的帳號。

**完成標準：** GED 成功連接自己的 Google Drive，並能列印檔案清單。

## 作業二：同步電腦與 Google Drive 指定資料夾

設定 `etc/task_drive_sync.yaml`，指定自己的 Google 帳號，以及要同步的本機資料夾和 Drive 資料夾。

### 操作步驟

1. 先列出 Google Drive 中的資料夾，找出要同步的資料夾名稱與路徑：

   ```bash
   bin/task_drive_sync_list.py
   ```

2. 編輯 `etc/task_drive_sync.yaml`：
   - `account`：填入 `etc/google_api.yaml` 中的帳號名稱。
   - `pairs`：設定本機資料夾名稱及 Google Drive 上對應的資料夾路徑。
3. 確認設定指向正確的資料夾：

   ```bash
   bin/task_drive_sync_list.py --pairs
   ```

4. 第一次同步前先預覽將進行的操作：

   ```bash
   bin/task_drive_sync_run.py --dry-run
   ```

5. 確認預覽內容無誤後，執行同步：

   ```bash
   bin/task_drive_sync_run.py
   ```

同步是雙向的，會依兩邊檔案的新增或修改情況進行傳輸。請務必先檢查 `--dry-run` 的結果，確認本機與雲端資料夾都選對，再執行正式同步。程式列出的待處理刪除項目不會在這一步自動刪除。

**完成標準：** 本機資料夾與指定的 Google Drive 資料夾成功完成同步。

## 安全提醒

- 不要將 `client_secret.json`、登入 token 或包含個人資料的檔案分享給他人。
- 不要把 OAuth 憑證或 token 放進專案的 Git 版本庫。
- 若 Google Cloud Console 要求啟用計費或綁定信用卡，請停止操作；本作業不需要這些設定。
