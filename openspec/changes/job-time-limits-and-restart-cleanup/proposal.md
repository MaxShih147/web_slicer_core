## Why

引擎佇列一次只執行一個工作。沒有時間上限的工作一旦卡住，後面所有工作都等不到。目前只有支撐生成有上限（120 秒）。量測（2026-12-07，M3）顯示 10M 導板的支撐要 52.6 秒，慢機器會超過 120 秒。agent 重啟後，磁碟上仍寫著 `pending`／`processing` 的 job 永遠不會完成，前端會一直等。另外，已送出並在佇列等待的切片與一鍵處理 job，狀態查詢回 `JOB_NOT_FOUND`。

這是前端 change `queue-wait-not-timeout`（DS-Online）的前提：前端不再把排隊時間算成逾時，所以每個工作都必須有上限。

## What Changes

- 支撐生成上限 120 → 300 秒。
- 抽殼（`generate-hollow`，以及一鍵處理的第一步）加上 120 秒上限。
- 切片：引擎連續 120 秒沒有任何 stdout 輸出就終止。不設總時間上限。
- agent 終止的 job 一律回報新代碼 `JOB_TIMEOUT`（支撐原本回 `SUPPORT_GENERATION_FAILED`）。**BREAKING（代碼）**：舊前端對未知代碼顯示一般失敗訊息，行為不壞。
- 測試開關：環境變數 `AGENT_TIME_LIMIT_OVERRIDE_SEC`（正數秒）取代上述所有上限。
- agent 啟動時，把磁碟上 `pending`／`processing` 的 job 改成 `failed` + 新代碼 `JOB_INTERRUPTED`（retryable）。
- 狀態查詢：已送出、在佇列等待的 job 回 `pending`，不再回 `JOB_NOT_FOUND`。

不在本 change：切片改用 `run_prusa_cli`、一鍵處理的行程內計算搬出去、取消、清理舊 job 資料夾。切割與匯出支撐點前端沒有使用，維持沒有上限。

## Capabilities

### New Capabilities

- `engine-job-time-limits`：各種佇列工作的時間上限、`JOB_TIMEOUT`、測試開關、重啟收尾與 `JOB_INTERRUPTED`、排隊中 job 的狀態查詢。

### Modified Capabilities

- `support-generation-error-codes`：「支撐生成引擎逾時」要求移到 `engine-job-time-limits`，上限與代碼改變。

## Impact

- `agent/sla_operations.py`、`agent/jobs.py`、`agent/ortho_pipeline.py`、`agent/main.py`、`agent/api_v2.py`、`agent/errors.py`、`agent/error_codes.py`。
- `docs/err_code_spec.md`、`docs/error_codes.json`（產生檔）。DS-Online 的 `api/error_codes.json` 要同步。
