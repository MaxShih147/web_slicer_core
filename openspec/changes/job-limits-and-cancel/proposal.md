## Why

《後端一溝通與排隊執行清單》的 task 3 與 task 4。

- 有幾種工作沒有時間上限：壓字、產生底座、口掃偵測、導板轉正（單獨呼叫時）、牙模的單一步驟、把存放區的模型擺好寫出。它們卡住時會一直佔著一個計算程式。切片只有「多久沒有輸出」的上限，一直有輸出但做不完的切片不會被結束。
- 工作送出後無法停止。畫面放棄等待或分頁關閉後，工作仍留在隊伍裡，後面的人要等它做完。

## What Changes

**上限（task 3）**

- 上限表（`agent/sla_operations.py`）新增：`GUIDE_ORIENT_TIMEOUT_SEC` 250、`BASE_TIMEOUT_SEC` 310、`BOOLEAN_TIMEOUT_SEC` 150、`MODEL_CHECK_TIMEOUT_SEC` 120、`ORTHO_STEP_TIMEOUT_SEC` 120、`MODEL_PLACE_TIMEOUT_SEC` 120、`SLICE_TOTAL_TIMEOUT_SEC` 1800。
- 這些計算超過上限時，計算程式被結束，請求回 409 `JOB_TIMEOUT`。壓字的 job 狀態也寫 `JOB_TIMEOUT`。
- 切片多一個總時間上限，與 120 秒沒有輸出的上限並存。
- 測試開關 `AGENT_TIME_LIMIT_OVERRIDE_SEC` 也取代這些新上限，包含切片的總時間。

**取消（task 4）**

- `POST /api/v2/slices/{job_id}/cancel`：排隊中的工作移出隊伍；處理中的工作結束它的引擎或計算程式，下一個工作開始。回 `data.cancelled`。
- 被取消的工作狀態為 `failed`、`error_code` 為新代碼 `JOB_CANCELLED`（409，可重送）。
- 一鍵處理的整串工作被取消時：已完成的模型保留結果；正在處理的模型與還沒開始的模型回報 `JOB_CANCELLED`。
- 排隊中的非切片工作，輪到時已經超過 120 秒沒有頁面查詢它，就不執行，回報 `JOB_CANCELLED`。切片不受這條規則影響。
- 請求等待中的計算（壓字、底座、口掃偵測、導板轉正等）：呼叫端斷線時結束計算程式。
- `/api/health` 的 `capabilities` 新增 `job_cancel_v1`。

不在本 change：切割與匯出支撐點的上限（畫面未使用）、工作清單、取消後由後端通知頁面。

## Capabilities

### Modified Capabilities

- `engine-job-time-limits`：請求等待中的計算與切片總時間都有上限。

### New Capabilities

- `job-cancel`：取消排隊中或處理中的工作。

## Impact

- `agent/engine_job_queue.py`、`agent/jobs.py`、`agent/api_v2.py`、`agent/auto_process.py`、`agent/sla_operations.py`、`agent/errors.py`、`agent/error_codes.py`、`agent/main.py`
- `docs/err_code_spec.md`、`docs/error_codes.json` 由產生器重寫。
- 舊畫面不受影響：沒有呼叫取消入口時，行為只多了上限與「沒有頁面查詢就不執行」。
