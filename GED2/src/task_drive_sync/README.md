# task_drive_sync：把指定帳號的 Drive 資料夾與本地雙向同步

把 Google Drive 上的資料夾跟本地的 `var/task_drive_sync/<組名>/` 一對一同步。只在你執行一鍵程式時才同步，沒有排程，也不常駐。

完整規格與設計決策見 [spec.md](spec.md)。

## 一鍵程式

全部在 **CTNotebook 根目錄**執行。

| 指令 | 做什麼 |
|------|--------|
| `bin/task_drive_sync_run.py` | 雙向同步全部組別 |
| `bin/task_drive_sync_delete.py` | 處理同步時列出的「待處理刪除」，一定會詢問 |
| `bin/task_drive_sync_list.py` | 列出 Drive 資料夾與 ID（唯讀），協助填設定檔 |

常用參數：

```bash
bin/task_drive_sync_run.py --dry-run            # 只列出要做的事，不傳輸、不改同步狀態
bin/task_drive_sync_run.py --only CTNotebook    # 只同步一組（可重複指定）
bin/task_drive_sync_run.py --direction pull     # 這次只做雲端 → 本地（push：只做本地 → 雲端）

bin/task_drive_sync_delete.py --dry-run          # 只列出待刪清單
bin/task_drive_sync_delete.py --only CTNotebook

bin/task_drive_sync_list.py                      # 「我的雲端硬碟」第一層的資料夾與 ID
bin/task_drive_sync_list.py 工作/B -r            # 遞迴列出某個資料夾
bin/task_drive_sync_list.py --pairs              # 檢查設定的每一組，統計檔案數、大小、會被略過的項目
```

## 首次設定

1. 在 Google Cloud Console 的專案中**啟用 Google Drive API**（可以跟 bills 共用同一個專案與 OAuth client）。
2. OAuth client 與帳號設定見根目錄 SETUP.md：在 `etc/google_api.yaml` 定義帳號，在 `etc/task_drive_sync.yaml` 用 `account: <帳號名稱>` 指定要同步哪個帳號的 Drive。
3. 登入：`bin/google_api_login.py <帳號名稱> drive`。程式申請的是完整的 Drive 讀寫權限，因為要能存取你原本就放在 Drive 上的資料夾；登入後會印出實際登入的帳號，請確認沒選錯。
4. 用 `bin/task_drive_sync_list.py` 找到要同步的資料夾，填進 `etc/task_drive_sync.yaml`（見下一節）。
5. 執行 `bin/task_drive_sync_list.py --pairs`，確認每一組都找得到。
6. 第一次同步前先跑 `bin/task_drive_sync_run.py --dry-run`，看過清單再正式執行。

## 設定檔 `etc/task_drive_sync.yaml`

```yaml
pairs:
  - name: CTNotebook                              # 本地資料夾名稱，也是 --only 用的名字
    drive_path: "CTNotebook"                      # 「我的雲端硬碟」底下的路徑
    drive_id: "1UpbAiPezpoLM2TUrCqn48kvQqBGdU4VJ" # 可選；填了就用 ID，雲端資料夾改名或搬家也不會斷
    # local: "var/task_drive_sync/CTNotebook"        # 可選；預設 local_root/name
```

其他參數：

| 參數 | 預設 | 說明 |
|------|------|------|
| `account` | （必填） | 同步哪個帳號的 Drive：`etc/google_api.yaml` 中的帳號名稱 |
| `local_root` | `var/task_drive_sync` | 本地同步根目錄 |
| `exclude` | `.DS_Store`、`*.tmp`、`~$*`、`Icon\r` | 兩邊都不同步的檔名樣式；被排除的資料夾整個不同步 |
| `max_file_size_mb` | `250` | 單檔上限，超過的兩個方向都略過 |
| `google_native_export` | docx／xlsx／pptx／pdf | Google 文件、試算表、簡報、繪圖匯出的格式 |

要加新的一組，就在 `pairs:` 下面照同樣格式多加一個 `- name: ...`。

## 同步規則

| 情況 | 結果 |
|------|------|
| 只有一邊新增或修改 | 傳到另一邊 |
| 兩邊都改過、內容不同 | **以本地為準**：雲端舊版先複製成「檔名 (雲端備份 日期).副檔名」，再用本地覆蓋。備份只留在雲端，不會下載 |
| 一邊刪除、另一邊沒動 | **不刪也不補**，列為「待處理刪除」，交給 `bin/task_drive_sync_delete.py` |
| 一邊刪除、另一邊改過 | 保留改過的版本，傳回去 |
| Google 文件／試算表／簡報／繪圖 | 單向匯出成 Office 格式（本地唯讀），雲端有修改才重新匯出。本地修改**不會上傳**，也不會被覆蓋 |
| 表單、地圖等無法匯出的類型、捷徑 | 略過 |
| 超過 250 MB，或 Google 原生檔匯出超過 10 MB | 略過 |
| Drive 同一資料夾有同名項目 | 依建立時間，本地第二個以後加 `(2)`、`(3)`；之後命名固定不變 |
| Drive 檔名含 `/` | 本地換成全形 `／`，雲端原名不變 |

同步程式不會刪除任何一邊的檔案，唯一會改動雲端既有檔案的情況是上面的衝突覆蓋，而且覆蓋前一定先留備份。

## 處理刪除 `bin/task_drive_sync_delete.py`

1. 先列出所有待刪除的項目，例如「[CTNotebook] 雲端已刪除 → 刪除本地 a.pdf（6.7 MB，2026-07-15 09:50）」。
2. 選 **[1] 逐一詢問**、**[2] 全部直接刪除**（要再輸入 `yes`）或 **[3] 取消**。
3. 逐一詢問時，每筆可以選：
   - `y` 刪除
   - `n` 這次跳過（下次仍會列出）
   - `r` 還原：把檔案複製回刪掉的那一邊
   - `a` 剩下的全部刪除（要再輸入 `yes`）
   - `q` 結束（剩下的都跳過）
4. 按 Ctrl-D 或輸入中斷，一律當成取消或結束，不會當成同意。

刪除的東西都救得回來：

- **雲端**：在 Drive 的垃圾桶裡，30 天內可以還原。
- **本地**：在 `var/task_drive_sync/.trash/<時間>/<組名>/原路徑`，搬回原位即可；確定不要了再自己清掉。

刪除前會重新檢查：列出清單後有人改過那個檔案，就跳過不刪。資料夾裡還有其他東西時保留資料夾。

## 本地檔案

| 路徑 | 內容 |
|------|------|
| `var/task_drive_sync/<組名>/` | 同步的資料夾 |
| `var/task_drive_sync/.state/<組名>.json` | 同步狀態：上次同步時兩邊的快照。**不要手動改**；刪掉等於下次重新做第一次同步 |
| `var/task_drive_sync/.trash/` | 本地被刪除的檔案 |
| `var/task_drive_sync/logs/` | `sync_<時間>.log`、`delete_<時間>.log` |
| `var/task_drive_sync/.tmp/` | 下載中的暫存檔，正常結束後是空的 |
| `var/task_drive_sync/.lock` | 防止同時執行兩個同步或刪除程序 |

`var/` 整個不進 Git，也不會被同步到別處；Drive 上那一份就是備份。

## 疑難排解

| 訊息 | 原因與處理 |
|------|-----------|
| 找不到 OAuth client 設定檔 | 見根目錄 SETUP.md 第 1 節 |
| Drive API 錯誤（HTTP 403） | 多半是 GCP 專案還沒啟用 Google Drive API |
| 已存的登入已失效 | 會自動走登入流程；也可以先 `bin/google_api_login.py <帳號> drive --logout` 再執行 |
| 沒有帳號 'xxx' | `etc/task_drive_sync.yaml` 的 `account` 要填 `etc/google_api.yaml` 中的帳號名稱 |
| 另一個同步或刪除程序正在執行 | 等它結束。確定沒有在跑時，`.lock` 檔案可以留著，鎖會隨程序結束自動釋放 |
| 中止：本地資料夾不存在 | 上次同步過的本地資料夾不見了（例如外接硬碟沒接上）。程式不會把它當成「全部刪除」。接回資料夾再執行；確定要重新開始就移走對應的 `.state/<組名>.json` |
| 中止：雲端資料夾跟上次同步的不是同一個 | 設定檔改指向別的資料夾。確定要改，就移走對應的 `.state/<組名>.json` |
| 同步狀態檔損壞 | 程式不會猜，直接停止。移走該檔案後重跑，等於重新做第一次同步（不會刪檔，兩邊內容不同的會當成衝突處理） |
| 匯出檔在本地被修改過 | Google 原生檔只會單向匯出。要保留修改，就把檔案另存成別的名稱 |

## 程式結構與測試

| 模組 | 職責 |
|------|------|
| `sync.py`、`delete.py`、`list.py` | 三支一鍵程式的實作 |
| `session.py` | 加鎖、讀取兩邊與同步狀態、同步前的安全檢查 |
| `planner.py` | 依本地、雲端、上次快照決定動作（純函式，不碰網路與檔案） |
| `executor.py` | 執行動作並逐筆更新同步狀態 |
| `drive.py` | Drive API 包裝，以及雲端項目的本地命名（`index()`） |
| `local.py`、`state.py`、`naming.py`、`config.py`、`prompt.py` | 本地掃描、同步狀態、檔名規則、設定、互動詢問（登入與 Drive API 在共用的 `src/google_api/`） |

測試在 `tests/task_drive_sync/`，用記憶體中的假 Drive（`fake_drive.py`），不需要網路：

```bash
.venv/bin/python -m pytest -q tests/task_drive_sync
```
