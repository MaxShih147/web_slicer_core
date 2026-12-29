## Why

agent 把每個工作的模型與結果寫在 `JOBS_DIR/<job_id>/`，完成後從不刪除，所以客戶電腦的磁碟用量只增不減。測試機上 17 個工作就有 363 MB，大模型的單一工作可達數百 MB。Launcher 1.0.8 會在升級後首次啟動清除一次，但之後仍會繼續累積。

前端在切片完成時就把結果下載走，不需要 agent 長期保留工作。

## What Changes

- agent 啟動後，以及之後每 6 小時，刪除超過 14 天沒有使用的工作資料夾。
- 「使用」包含任何以該工作編號發出的請求，不只是建立時間。
- 排隊中、執行中的工作一律不刪。
- 閒置超過期限、尚未執行的 pending job，連同記憶體中的項目與暫存檔一起移除。
- 環境變數 `AGENT_JOB_RETENTION_HOURS` 可調整期限，`0` 表示停用。
- 只在 Launcher 指定 `BUNDLE_JOBS_DIR` 時預設啟用；從原始碼執行時預設停用，避免刪掉開發者的工作資料。
- 已刪除的工作回既有的 `JOB_NOT_FOUND`，不新增錯誤代碼。
- 布林運算中途發生例外時，把該工作標為失敗，避免它停在 `processing` 而無法清除。回給呼叫端的錯誤不變。

不在本 change：總容量上限、檔案庫（`file_library`）、Launcher 的一次性清除、讓使用者在介面上手動清除、縮減單一工作內的中間檔、模型存放區（已有自己的清除）。

## Capabilities

### New Capabilities

- `agent-job-retention`：工作資料夾的保留期限、最後使用時間、不可刪除的工作、執行時機、失敗處理與設定。

### Modified Capabilities

（無。`pending-job-memory` 目前只在尚未歸檔的 `agent-large-model-perf` 裡，還不在 `openspec/specs/`。它規定「暫存」不會刪除 pending job，這一點不變；到期移除是本 change 新增的另一個機制。）

## Impact

- `agent/jobs.py`（到期判斷與刪除）、`agent/api_v2.py`（pending job 的移除、布林運算的失敗狀態與 `parent_job_id`）、`agent/job_usage.py`（新檔，記錄使用時間）、`agent/main.py`（掛上 middleware、背景工作）、`agent/auto_process.py`（沒有執行的模型標為失敗）、`agent/config.py`（設定，並與 `agent/model_store.py` 共用保留天數）。
- DS-Online：行為不變。`slicingService.js` 中「後端 job 目錄無 TTL」的註解要更新。
- Bundle-Launcher：不需修改。
