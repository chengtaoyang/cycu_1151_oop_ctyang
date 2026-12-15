# task_drive_sync：把指定帳號的 Drive 資料夾與本地雙向同步

## 原始需求（初稿）

我需要一個 google drive 的同步管理程式
功能需求：

- 能夠自動同步 Google Drive 上的檔案與本地端資料夾
- 支援雙向同步，確保本地端與 Google Drive 的檔案一致
- 可以一鍵同步所有設定的資料夾（使用bin 指定的執行檔）
- 可以透過設定檔案指定同步的目錄 ,我希望可以一對一對應
  例如：
- Google Drive 資料夾 A 對應 var/task_drive_sync/A
- Google Drive 資料夾 B 對應 var/task_drive_sync/B

---

## 1. 目標與範圍

### 要做

- 設定檔列出多組「Drive 資料夾 ↔ 本地資料夾」，每組一對一。
- `bin/task_drive_sync_run.py` 一鍵同步全部；也可以只同步指定的一組。
- 雙向同步：新增、修改都會傳到另一邊。
- **刪除另外處理**：同步程式不刪除任何檔案。刪除由獨立的 `bin/task_drive_sync_delete.py` 處理，執行前一定會詢問使用者（見 §5）。
- 兩邊都改了同一個檔案時，**以本地為準**，雲端的舊版本另存一份備份（見 §4.3）。
- Google 文件、試算表、簡報匯出成 Office 格式放到本地（唯讀，見 §4.5）。
- 單檔大小上限 250 MB，超過的檔案略過並在摘要中列出。
- 可以先預覽（`--dry-run`），只列出將要做的動作。

### 不做（第一版）

- 常駐背景監看、排程或任何自動觸發。同步**只在使用者主動執行一鍵程式時**發生；初稿的「自動同步」指的是一鍵執行後自動比對、處理所有設定的資料夾，不需要逐一手動操作。
- 共用雲端硬碟（Shared Drive）。只支援「我的雲端硬碟」，第二版再加。
- Google 原生檔案的雙向編輯（本地修改不會寫回 Google 文件）。
- 權限、分享設定、檔案註解的同步。

## 2. 目錄與檔案（依 CLAUDE.md 慣例）

| 路徑                                           | 內容                                                                  | 進 Git |
| ---------------------------------------------- | --------------------------------------------------------------------- | :----: |
| `bin/task_drive_sync_run.py`                  | 一鍵同步入口，薄 wrapper，用 `runpy` 執行 `src/task_drive_sync/sync.py` |   ✅   |
| `bin/task_drive_sync_delete.py`                | 刪除同步入口，執行 `src/task_drive_sync/delete.py`                      |   ✅   |
| `bin/task_drive_sync_list.py`                  | 只列出 Drive 上的資料夾與 ID，方便填設定檔                            |   ✅   |
| `src/task_drive_sync/`                         | 實作（模組拆分見 §7）                                                |   ✅   |
| `src/task_drive_sync/README.md`                | 使用說明                                                              |   ✅   |
| `etc/task_drive_sync.yaml`                     | 同步對應表與一般參數                                                  |   ✅   |
| `~/.config/google_api/client_secret.json`   | OAuth client（帳號設定見 `etc/google_api.yaml`）                     |   ❌   |
| 鑰匙圈 `google_api` 或 `~/.config/google_api/<帳號>/drive.json` | OAuth token（由 `src/google_api/` 管理）            |   ❌   |
| `var/task_drive_sync/<名稱>/`                  | 同步的本地資料夾                                                      |   ❌   |
| `var/task_drive_sync/.state/<名稱>.json`       | 每組的同步狀態（上次同步時兩邊的快照）                                |   ❌   |
| `var/task_drive_sync/.trash/<日期時間>/`       | 本地端被刪除的檔案先搬到這裡                                          |   ❌   |
| `var/task_drive_sync/logs/`                    | 每次執行的紀錄                                                        |   ❌   |
| `tests/task_drive_sync/`                       | pytest                                                                |   ✅   |

> 本地路徑 `var/task_drive_sync/A` 跟初稿一致，也符合「`var/<專案>/`」慣例。

## 3. 設定檔 `etc/task_drive_sync.yaml`

```yaml
# bin/task_drive_sync_run.py、bin/task_drive_sync_delete.py 的設定。只放一般參數，不放帳號密碼。

# 要同步哪個 Google 帳號的 Drive：etc/google_api.yaml 中的帳號名稱
account: personal

# 本地同步根目錄；相對路徑以專案根目錄為基準
local_root: "var/task_drive_sync"

# 同步對應表：一組一對一
pairs:
  - name: A                     # 本地資料夾名稱，也是 --only 用的名字
    drive_path: "A"             # 「我的雲端硬碟」底下的路徑
    # drive_id: "1AbC..."       # 可選：填了就用 ID，資料夾在 Drive 上改名或搬家也不會斷
    # local: "var/task_drive_sync/A"   # 可選：預設 local_root/name
  - name: B
    drive_path: "工作/B"

# 不同步的檔名樣式（兩邊都適用）
exclude:
  - ".DS_Store"
  - "*.tmp"
  - "~$*"          # Office 暫存檔
  - "Icon\r"

# 單檔大小上限（MB）；超過的檔案兩個方向都略過，並在摘要中列出
max_file_size_mb: 250

# Google 原生檔案匯出的格式
google_native_export:
  document: docx       # Google 文件
  spreadsheet: xlsx    # Google 試算表
  presentation: pptx   # Google 簡報
  drawing: pdf         # Google 繪圖
  # 其他類型（表單、地圖、網站等）無法匯出，一律略過
```

## 4. 同步演算法（`bin/task_drive_sync_run.py`）

### 4.1 三方比對

只比兩邊會分不出「本地新增」和「雲端刪除」。所以每組另外存一份**上次同步完成時的快照**（state），每個檔案比三份資料：

- **L**：本地現況（相對路徑、大小、mtime、MD5）
- **R**：Drive 現況（file ID、相對路徑、大小、modifiedTime、md5Checksum）
- **S**：上次同步時的快照（兩邊各自的上述資訊）

判斷「有沒有改過」：

- 本地：大小或 mtime 跟 S 不同時，再算 MD5 確認。mtime 一樣就不算 MD5，比較省時。
- 雲端：`md5Checksum` 跟 S 不同就算改過。Drive 對一般檔案會提供這個值。

### 4.2 決策表

| 本地 vs S  | 雲端 vs S  | 動作                                                      |
| ---------- | ---------- | --------------------------------------------------------- |
| 沒變       | 沒變       | 不動                                                      |
| 新增／修改 | 沒變       | 上傳                                                      |
| 沒變       | 新增／修改 | 下載                                                      |
| 修改       | 修改       | 兩邊 MD5 相同就只更新 S；不同就是**衝突**，見 §4.3        |
| 新增       | 新增       | 同上                                                      |
| 刪除       | 沒變       | **不動**，記為「待處理刪除」，交給 §5                     |
| 沒變       | 刪除       | **不動**，記為「待處理刪除」，交給 §5                     |
| 修改       | 刪除       | 保留修改過的版本，重新上傳                                |
| 刪除       | 修改       | 保留修改過的版本，重新下載                                |
| 刪除       | 刪除       | 從 S 移除                                                 |

- 資料夾也照這張表處理。空資料夾一樣要同步。
- 「待處理刪除」不會被同步程式補回去，S 會保留這筆紀錄，直到使用者用 §5 的刪除程式處理。
- 同步結束時，如果有待處理刪除，摘要會提示：「有 N 個檔案在其中一邊被刪除，請執行 `bin/task_drive_sync_delete.py` 處理」。

### 4.3 衝突處理：以本地為準，雲端保留備份

兩邊都改過、而且內容不同時：

1. 先在 Drive 的同一個資料夾中，把雲端目前的版本**複製**一份，命名為 `檔名 (雲端備份 2026-11-27 0930).副檔名`。
2. 再把本地版本上傳，**覆蓋原本的雲端檔案**（用 `files.update` 更新同一個 file ID，Drive 的版本紀錄也會保留）。
3. 結果是雲端有兩份（本地版本＋雲端舊版備份），本地只有本地版本。
4. 備份檔在 S 中標記為 `conflict_backup`，**不會下載到本地**，以免本地資料夾越來越亂。需要時可以直接到 Drive 上查看。
5. 衝突在執行結束的摘要中逐一列出。

「本地新增、雲端也新增同名檔案」也照這個方式處理。

### 4.4 第一次同步（沒有 S）

- 只有一邊有的檔案就複製到另一邊。
- 兩邊都有、MD5 相同：直接記入 S。
- 兩邊都有、內容不同：照 §4.3 處理（以本地為準，雲端留備份）。
- 建議第一次先跑 `--dry-run` 看清單。

### 4.5 Drive 特有的狀況

- **Google 原生檔案**（文件、試算表、簡報、繪圖）沒有實體檔案，也沒有 MD5：
  - 依 `google_native_export` 匯出成 Office 格式放到本地，例如 Google 文件「會議記錄」匯出成 `會議記錄.docx`。
  - 本地檔案設成**唯讀**。是否有變動依雲端的 `modifiedTime` 判斷，雲端有變動才重新匯出。
  - **單向**：本地修改不會上傳。如果本地的匯出檔被改了（例如取消唯讀後編輯），同步時發出警告並略過，不覆蓋本地檔案。
  - 匯出檔如果跟本地一般檔案同名（例如雲端同時有 Google 文件「報告」和 `報告.docx`），匯出檔改名為 `報告 (Google 文件).docx`。
  - Drive API 匯出的上限是 10 MB；超過時略過並在摘要中列出。
  - 表單、地圖、網站等無法匯出的類型一律略過。
- **單檔超過 `max_file_size_mb`**：上傳和下載都略過，在摘要中列出檔名與大小。已經在 S 中的檔案如果變大超過上限，也不會傳送，只會發出警告。
- **大檔傳輸**：超過 5 MB 的檔案用 resumable upload 上傳；下載用分塊下載，邊下載邊算 MD5。
- **同一資料夾可以有同名檔案**（含只差大小寫），但本地不行。依建立時間，第二個以後的本地檔名加上 `(2)`、`(3)`；上次同步時已經命名過的沿用原名（S 中以 file ID 對應），所以命名穩定不會跳動。雲端上的名稱不會被改，摘要會列出本地名稱跟 Drive 不同的項目。
- **檔名中的 `/`** 在本地是路徑分隔，換成全形 `／`。已在 Drive 上的檔案之後都用 file ID 更新，所以雲端原名不會被改。`:` 在 macOS 的檔案系統可以直接使用（Finder 顯示成 `/`），**不轉換**（實作時決定，避免已下載的檔案被改名）。
- **捷徑（shortcut）**：第一版略過。

### 4.6 安全機制

- 每組同步前先算好完整的動作清單（plan），再執行。`--dry-run` 只印出 plan。
- 同步程式**完全不刪除**任何一邊的檔案；唯一會改動雲端既有檔案的情況是 §4.3 的覆蓋，而且覆蓋前一定先留備份。
- 本地資料夾不存在、或 Drive 資料夾找不到時，**中止該組**，不要當成「全部被刪了」。
- 每個動作完成後馬上寫入 S（或每 N 個動作寫一次）。中途斷線或 Ctrl-C 時，下次可以從中斷處接續，不會誤判。
- 同一時間只允許一個程序（同步或刪除）：在 `var/task_drive_sync/.lock` 加鎖，避免不小心在兩個終端機同時執行。
- 下載先寫暫存檔，完成並驗證 MD5 後再 rename 成正式檔名。

## 5. 刪除同步（`bin/task_drive_sync_delete.py`）

### 5.1 流程

1. 跟同步程式一樣讀取 L、R、S，找出「待處理刪除」：
   - 本地已刪、雲端沒變 → 候選動作：**刪除雲端**
   - 雲端已刪、本地沒變 → 候選動作：**刪除本地**
2. 沒有待處理刪除就印出「沒有需要處理的刪除」並結束。
3. 列出完整清單（依組別分開），每筆顯示：在哪一邊被刪、另一邊要刪的檔案路徑、大小、最後修改時間。
4. 詢問處理方式：

```
共 12 個檔案待刪除（A：9、B：3）
  [1] 逐一詢問
  [2] 全部直接刪除
  [3] 取消
請選擇：
```

5. 選「逐一詢問」時，每個檔案問一次：

```
[A] 雲端已刪除 → 刪除本地 報告/2026Q3.xlsx（1.2 MB，2026-11-20 14:03）
  y：刪除   n：這次跳過   r：還原（把檔案複製回已刪除的那一邊）
  a：剩下的全部刪除   q：結束
>
```

6. 選「全部直接刪除」時，要再確認一次（輸入 `yes`），避免誤按。

### 5.2 各選項的效果

| 選項       | 效果                                         | S 的處理       |
| ---------- | -------------------------------------------- | -------------- |
| y 刪除     | 刪除另一邊的檔案                             | 移除紀錄       |
| n 跳過     | 這次不處理，下次同步和刪除時仍列為待處理     | 保留           |
| r 還原     | 把檔案從還在的那一邊複製回已刪除的那一邊     | 更新為已同步   |
| a 全部刪除 | 對剩下的每一筆都執行 y（要再輸入 yes 確認，否則回到同一筆）                       | 同 y           |
| q 結束     | 剩下的都當成 n                               | 保留           |

### 5.3 刪除方式與安全

- 刪雲端：一律設成 `trashed=true`，放進 Drive 垃圾桶（30 天內可以救回），不永久刪除。
- 刪本地：搬到 `var/task_drive_sync/.trash/<日期時間>/<組名>/<原相對路徑>`，不直接刪除。
- 刪除資料夾時，先刪資料夾內的檔案。資料夾內如果還有不在待刪清單中的檔案（例如另一邊有新增），就保留該資料夾並發出警告。
- 執行前重新檢查一次另一邊的檔案是否在列出清單後又被修改過；有修改就跳過那一筆。
- 每一筆的處理結果都寫進 `var/task_drive_sync/logs/`。

### 5.4 指令

```bash
bin/task_drive_sync_delete.py                # 處理全部組別的待處理刪除
bin/task_drive_sync_delete.py --only A       # 只處理 A
bin/task_drive_sync_delete.py --dry-run      # 只列出清單，不詢問也不刪除
```

不提供跳過確認的參數，刪除一定要經過互動確認。

## 6. 認證

- 帳號與登入由專案共用的 `src/google_api/` 處理：`etc/task_drive_sync.yaml` 的 `account` 指向 `etc/google_api.yaml` 中的帳號名稱；token 依「帳號 × 服務」分開存（鑰匙圈 `google_api` / `<帳號>/drive`，或 `~/.config/google_api/<帳號>/drive.json`），跟 Gmail 的 token 分開。
- Scope 用 `https://www.googleapis.com/auth/drive`。
  - `drive.file` 只能存取本程式自己建立的檔案，看不到使用者原本就放在 Drive 上的資料夾 A、B，所以不能用。
- OAuth client 可以跟 bills 共用同一個 GCP 專案，但要在 GCP 專案中啟用 **Google Drive API**。
- 登入／登出用 `bin/google_api_login.py <帳號> drive [--logout]`。

## 7. 程式結構 `src/task_drive_sync/`

| 模組            | 職責                                                                                                                 |
| --------------- | -------------------------------------------------------------------------------------------------------------------- |
| `sync.py`     | 同步 CLI：解析參數、讀設定、逐組呼叫同步、印摘要                                                                     |
| `delete.py`   | 刪除 CLI：找出待處理刪除、互動詢問、執行刪除或還原                                                                   |
| `config.py`   | 讀取並驗證 `etc/task_drive_sync.yaml`，輸出 `Pair` 資料類別                                                        |
| `drive.py`    | 同步專用的 `index()`／`RemoteScan`（決定本地名稱）；Drive API 包裝本身在共用的 `src/google_api/drive.py`        |
| `local.py`    | 掃描本地檔案、計算 MD5、套用 exclude 與大小上限、安全寫入、搬到 `.trash`、設定唯讀                                 |
| `state.py`    | 讀寫 `.state/<名稱>.json`，原子寫入                                                                                |
| `planner.py`  | **純函式**：輸入 L、R、S，輸出同步動作清單與待處理刪除清單。不碰網路和檔案系統，是測試重點                     |
| `executor.py` | 依動作清單實際執行，逐筆更新 state                                                                                   |
| `prompt.py`   | 刪除程式的互動詢問（輸入函式可以替換，方便測試）                                                                     |
| `naming.py`   | 衝突備份檔名；其餘檔名規則來自共用的 `src/google_api/drive_local.py`（與 task_drive_dump 共用）                    |

## 8. 同步指令與執行方式

```bash
bin/task_drive_sync_run.py                 # 同步全部
bin/task_drive_sync_run.py --only A        # 只同步 A（可重複指定）
bin/task_drive_sync_run.py --dry-run       # 只列出將要做的動作
bin/task_drive_sync_run.py --direction pull   # 這次只下載（push：只上傳；預設 both）
bin/task_drive_sync_list.py [路徑]           # 列出 Drive 資料夾與 ID，協助填設定
```

結束時印出摘要，例如：

```
[A] ↑ 上傳 3  ↓ 下載 5  ⇣ 匯出 2  ⚠ 衝突 1  ⊘ 略過 1  ✗ 待處理刪除 2
    衝突：報告.docx → 以本地為準；雲端舊版另存為「報告 (雲端備份 2026-11-27 0930).docx」
    略過：影片/會議錄影.mp4（812 MB，超過 250 MB 上限）
    有 2 個檔案在其中一邊被刪除，請執行 bin/task_drive_sync_delete.py 處理
[B] 無變更
```

只由使用者手動執行，不設排程、不常駐。兩次同步的間隔可能很長，第一次跑或很久沒跑時，建議先用 `--dry-run` 看動作清單再正式執行。

## 9. 測試計畫 `tests/task_drive_sync/`

- `test_planner.py`：§4.2 決策表的每一列，以及第一次同步、衝突（以本地為準）、重名、大小上限、Google 原生檔、資料夾消失時中止。用假資料，不需要網路。
- `test_naming.py`：非法字元轉換與還原、衝突備份檔名、`(2)` 編號、匯出檔名衝突。
- `test_local.py`：在 `tmp_path` 中掃描、exclude、大小上限、搬到 `.trash`、唯讀設定。
- `test_state.py`：原子寫入、中斷後重新讀取。
- `test_executor.py`：用假的 `Drive` 物件（記憶體中的字典）跑完整流程。連續同步兩次，第二次必須「無變更」；衝突後雲端必須有兩份、本地只有一份，而且下一次同步不會下載備份檔。
- `test_delete.py`：用假的輸入函式模擬 `[1]`、`[2]`、`[3]` 與 y、n、r、a、q 各選項，確認刪除、跳過、還原的結果與 S 的變化；確認同步程式從不刪除檔案。
- 真正連 Drive 的整合測試標成 `@pytest.mark.integration`，預設不跑；手動測試時建一個專用測試資料夾。

## 10. 實作階段

> 2026-11-27：六個階段全部完成。使用說明見 [README.md](README.md)。

| 階段    | 內容                                                                                                     | 完成標準                                                       |
| ------- | -------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------- |
| 1. 基礎 | `config`、`auth`、`drive` 的列檔，`bin/task_drive_sync_list.py`                                    | 能登入並列出 Drive 上 A、B 的內容                              |
| 2. 單向 | `local`、下載、上傳（含 resumable、250 MB 上限）、`--direction pull/push`                            | 可以把 A 完整拉到本地，再推回空的測試資料夾                    |
| 3. 雙向 | `state`、`planner`、`executor`、衝突處理、安全機制                                                 | §9 中同步相關的測試全部通過；在測試資料夾手動驗證決策表每一列 |
| 4. 刪除 | `delete.py`、`prompt.py`、`bin/task_drive_sync_delete.py`                                            | `test_delete.py` 通過；手動測試兩種模式與每個選項            |
| 5. 完善 | Google 原生檔匯出、重名、檔名轉換、摘要與 log                                                            | 實際用 A、B 手動同步多次都沒有問題                             |
| 6. 收尾 | `src/task_drive_sync/README.md`、根目錄 README 的「一鍵程式」與 `src/` 表格、`requirements.txt` 註記 | 依 CLAUDE.md 更新完成                                          |

相依套件：`google-api-python-client`、`google-auth-oauthlib`、`keyring` 都已經在 `requirements.txt` 中（task_gmail_bills 用的），只要在註解加上 google_drive 也會使用即可，不必新增套件。

## 11. 已確認事項

1. **Google 原生檔案**：匯出成 Office 格式（docx／xlsx／pptx），本地唯讀、單向（§4.5）。
2. **衝突策略**：以本地為準，雲端舊版另存一份備份，所以雲端會有兩份（§4.3）。
3. **刪除同步**：同步程式不刪檔；另外用 `bin/task_drive_sync_delete.py` 處理，提供「逐一詢問」與「全部直接刪除」兩種模式（§5）。
4. **本地路徑**：`var/task_drive_sync/<名稱>`。
5. **檔案大小**：單檔上限 250 MB，超過的略過並列在摘要中。
