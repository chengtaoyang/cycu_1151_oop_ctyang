# task_drive_dump：把指定帳號的 Google Drive 整個下載到本地

把 `etc/task_drive_dump.yaml` 中 `account` 指定帳號的「我的雲端硬碟」（或其中一個資料夾）整個下載到
`var/task_drive_dump/<name>/`，**以雲端為準覆蓋本地**。只讀取雲端，不會改動 Drive 上的任何東西。

跟 `task_drive_sync` 的差別：`task_drive_sync` 是指定資料夾的**雙向**同步；這個任務是**單向**、整個 Drive 的下載。

## 使用

```bash
cp -n home/users/etc/task_drive_dump.yaml etc/   # 第一次：複製範例，改 account
bin/google_api_login.py <帳號名稱> drive          # 第一次：登入 Drive
bin/task_drive_dump_run.py --dry-run             # 先預覽：會下載多少、覆蓋哪些本地修改、略過哪些（前景）
bin/task_drive_dump_run.py                       # 在背景下載（同 nohup），印出 pid 與 log 位置
bin/task_drive_dump_run.py                       # 再執行一次：已在執行就只顯示 pid，不會重複啟動
tail -f var/task_drive_dump/logs/dump_<時間>.log  # 看進度
bin/task_drive_dump_kill.py                      # 中途停止：存好進度再結束
bin/task_drive_dump_run.py --prune               # 另外把「本地有、雲端沒有」的檔案搬到 .trash
bin/task_drive_dump_run.py --foreground          # 在前景執行，輸出直接顯示在終端機
```

### 背景執行與停止

- 預設在背景執行，脫離目前的終端機：關掉終端機或 SSH 斷線都不影響下載。
- pid 記在 `var/task_drive_dump/run.pid`（背景程序自己寫入、結束時刪除）。再執行 `task_drive_dump_run.py` 時，
  如果該 pid 還在執行（並確認真的是 task_drive_dump），就只顯示 pid 與 log 位置；程序已經不在的舊 pid 檔會自動清掉。
- 背景程序沒辦法開瀏覽器登入，所以**第一次要先在前景登入**：`bin/google_api_login.py <帳號> drive`。
  沒有 token 時背景程序會直接結束，並把原因印在終端機上。
- `bin/task_drive_dump_kill.py` 送 SIGTERM：程式會存好進度、清掉下載暫存檔再結束（最多等 60 秒，`--timeout` 可改）。
  等不到結束可以加 `--force` 強制終止（kill -9）；已下載的檔案仍在，下次會重新比對，Google 原生檔可能會重新匯出一次。
- 前景執行時按 Ctrl-C，效果跟 kill 一樣。

不論怎麼中斷，直接重跑即可：已完成的檔案不會重新下載，從中斷處繼續。

## 規則

| 情況 | 處理 |
|---|---|
| 雲端有、本地沒有 | 下載 |
| 雲端內容變了（MD5 或修改時間跟上次不同） | 重新下載，覆蓋本地 |
| 本地在上次下載後被改過 | **用雲端覆蓋**；被覆蓋的本地版本先搬到 `.trash/<時間>/` |
| 本地已有內容相同的檔案（例如從別處複製來的） | 不下載，只記錄 |
| 雲端只是改名或搬位置 | 在本地直接搬過去，不重新下載 |
| Google 文件／試算表／簡報／繪圖 | 依 `google_native_export` 匯出（預設 docx／xlsx／pptx／pdf） |
| 表單、地圖、協作平台等無法匯出的原生檔、捷徑 | 略過，列在摘要中 |
| 超過 Google 10 MB 匯出上限的原生檔、超過 `max_file_size_mb` 的檔案 | 略過 |
| 本地有、雲端沒有 | 只列出；加 `--prune` 才搬到 `.trash/<時間>/`，**不會直接刪除** |

- 範圍是「我的雲端硬碟」：不含「與我共用」和共用雲端硬碟。
- 本地檔名規則跟 `task_drive_sync` 相同（`src/google_api/drive_local.py`）：`/` 換成全形 `／`、同名項目加 `(2)`、
  原生檔跟一般檔案撞名時改叫「報告 (Google 文件).docx」。
- 下載的檔案修改時間設成雲端的修改時間。
- 換來源資料夾（`drive_path`／`drive_id`）時程式會停止，避免把不同來源混在一起；請換一個 `name`。

## 本地結構

```
var/task_drive_dump/
├── <name>/              下載下來的內容（name 預設等於 account）
├── .state/<name>.json   每個檔案上次下載的雲端版本與本地大小、時間
├── .trash/<時間>/        被覆蓋的本地版本、--prune 移走的檔案（確認不需要後自己刪）
├── .tmp/                下載中的暫存檔（每次開始時清空）
├── run.pid              背景執行中的 pid（結束時自動刪除）
└── logs/dump_<時間>.log  每次執行的紀錄
```

## 程式結構

| 檔案 | 用途 |
|---|---|
| `config.py` | 讀取並驗證 `etc/task_drive_dump.yaml` |
| `dumper.py` | `plan()` 比對雲端、state 與本地，決定每個檔案怎麼處理；`Runner` 實際下載、搬移、備份 |
| `run.py` | 命令列：預設在背景啟動自己（`--_child`）；前景／背景程序實際執行：鎖、連線、印摘要、寫 log |
| `proc.py` | pid 檔：記錄、確認是否仍在執行（`ps` 核對命令列）、停止 |
| `kill.py` | `bin/task_drive_dump_kill.py` 的實作 |

Drive API、登入與檔名規則都在共用層 `src/google_api/`。測試：`tests/task_drive_dump/`（用假 Drive，不連網路）。
