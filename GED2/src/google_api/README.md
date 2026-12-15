# google_api：Google 帳號層（各任務共用）

把「帳號」跟「任務」分開：這裡負責有哪些 Google 帳號、怎麼登入、token 存哪，以及 Gmail／Drive 的 API 包裝；
任務（`src/task_gmail_bills/`、`src/task_drive_sync/`、`src/task_drive_dump/`…）只在自己的設定檔寫 `account: <帳號名稱>`。

```
etc/google_api.yaml                 帳號清單（名稱、email、OAuth client、token_store）
        │
src/google_api/
  accounts.py   讀取帳號設定
  oauth.py      登入、token 存放（auto／keyring／file）、SSH 遠端登入
  gmail.py      Gmail 唯讀包裝（搜尋、讀信、下載附件）
  drive.py      Drive 包裝（路徑→ID、走訪、上傳、下載、匯出、丟垃圾桶）
  drive_local.py  Drive → 本地的共用規則：本地檔名、原生檔匯出格式、index()（sync 與 dump 共用）
  login.py      bin/google_api_login.py 的實作
        │
任務：etc/task_gmail_bills.yaml  account: work      → open_gmail("work")
      etc/task_drive_sync.yaml   account: personal  → open_drive("personal")
      etc/task_drive_dump.yaml   account: personal  → open_drive("personal")
```

## 在任務裡使用

```python
from src.google_api import ERRORS, open_drive, open_gmail

gmail = open_gmail(cfg.account)   # 沒登入過會走登入流程；interactive=False 則直接報錯（排程用）
drive = open_drive(cfg.account)
```

帳號設定錯誤或登入失敗會丟出 `ERRORS` 中的例外（`AccountError`、`AuthError`），任務程式攔下來印訊息即可。

## token

- 依「帳號 × 服務」分開存：Gmail 只申請唯讀，Drive 申請讀寫，彼此不共用。
  - 鑰匙圈：服務 `google_api`，帳號 `<帳號名稱>/gmail`、`<帳號名稱>/drive`
  - 檔案：`~/.config/google_api/<帳號名稱>/gmail.json`、`drive.json`（權限 600）
- `token_store`（`auto`／`keyring`／`file`）與遠端登入方式見根目錄 SETUP.md。
- 要加新服務（例如 Calendar）：在 `oauth.py` 的 `SERVICES` 加一筆 scope，再寫對應的包裝與 `open_*()`。

## 測試

`tests/google_api/`（不連 Google）。
