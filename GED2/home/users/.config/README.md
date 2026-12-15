# 使用者家目錄 `~/.config/` 的設定範例

這個資料夾對應**每位使用者自己家目錄**底下的 `~/.config/`：要用這個 package，就要在自己的家目錄建立這些設定。
這裡只放格式範例（假值），**不能直接使用**。真正的檔案放在 `~/.config/`，不在專案裡，也絕對不要 commit。

> 專案裡的 `etc/` 放一般參數（範例在 `home/users/etc/`）；`~/.config/` 放**機密與每個人自己的登入狀態**。

## 要建立的東西

```
~/.config/
├── google_api/                       權限 700
│   ├── client_secret.json            ★你要建立：Google Cloud 下載的 OAuth client（權限 600）
│   ├── <帳號名稱>/                    程式自動產生，帳號名稱 = etc/google_api.yaml 的 accounts
│   │   ├── gmail.json                程式自動產生：Gmail 唯讀 token（鑰匙圈不能用時才會有）
│   │   └── drive.json                程式自動產生：Drive 讀寫 token（鑰匙圈不能用時才會有）
│   └── …
└── task_gmail_bills/                 權限 700
    └── state.json                    程式自動產生：已處理的信與檢查點
```

| 路徑 | 誰建立 | 範例 | 說明 |
|---|---|---|---|
| `~/.config/google_api/client_secret.json` | **你** | [`google_api/client_secret.json.example`](google_api/client_secret.json.example) | 從 Google Cloud Console 下載「電腦版應用程式」的 OAuth client，步驟見 SETUP.md 第 1 節 |
| `~/.config/google_api/<帳號>/gmail.json`、`drive.json` | 程式 | — | 執行 `bin/google_api_login.py <帳號> gmail\|drive` 時產生；macOS 或有解鎖鑰匙圈時改存鑰匙圈，不會有這些檔 |
| `~/.config/task_gmail_bills/state.json` | 程式 | — | 第一次執行 `bin/task_gmail_bills_fetch.py` 時產生；可在 `etc/task_gmail_bills.yaml` 用 `state` 改位置 |

不同帳號要用不同的 OAuth client 時，可以多放幾份（例如 `client_secret_personal.json`），
再在 `etc/google_api.yaml` 該帳號底下用 `client_secret:` 指定。

## 第一次設定

```bash
# 1. 建立資料夾並收緊權限
mkdir -p ~/.config/google_api ~/.config/task_gmail_bills
chmod 700 ~/.config/google_api ~/.config/task_gmail_bills

# 2. 放 OAuth client（用你從 Google Cloud 下載的檔案，不是這裡的範例）
mv ~/Downloads/client_secret_*.json ~/.config/google_api/client_secret.json
chmod 600 ~/.config/google_api/client_secret.json

# 3. 在專案根目錄複製一般設定範例、登入
cp -n home/users/etc/*.yaml etc/      # 再編輯 etc/google_api.yaml 的 accounts
bin/google_api_login.py <帳號名稱> gmail
bin/google_api_login.py <帳號名稱> drive
bin/google_api_login.py               # 確認每個帳號的登入狀態
```

## 注意

- **不要複製別人的 token 或 `state.json`**：它們屬於原本那個人的信箱與 Drive。
- 每台機器各自登入一次，不要在機器之間複製 token。
- 不再需要時：`bin/google_api_login.py <帳號> --logout` 會同時清除鑰匙圈與 token 檔。
