## Why

後端有兩段程式負責啟動引擎。支撐、抽殼、切割走 `run_prusa_cli`；切片在 `run_slicing` 裡自己啟動。切片那一段有兩個缺口：

- 因為沒有輸出而被終止時，沒有把引擎的 stderr 存下來，事後無法知道引擎卡在哪裡。
- 呼叫端被取消時（服務關閉）不終止引擎，引擎留在背景。

取消工作（執行清單 task 4）需要「結束引擎」這個動作。兩段程式就要做兩次。

實測另外發現：agent 收到停止訊號後，uvicorn 會一直等背景工作做完，不會取消它。所以 `run_prusa_cli` 的取消分支在服務關閉時從來沒有被呼叫，支撐也一樣。

這是《後端一溝通與排隊執行清單》的 task 1。本分支先合入 `origin/feature/kuroshio-slice`，因為它也改 `run_slicing` 的啟動程式。

## What Changes

- `run_prusa_cli` 新增三個選項：`read_stdout`（逐行讀 stdout 的函式）、`stall_timeout_sec`（多久沒有輸出的上限）、`env`（額外的環境變數）。
- `run_slicing` 改用 `run_prusa_cli`。自己的啟動、監看、終止程式刪除。兩個引擎（`SLICER_ENGINE_CLI`、`SLA_ENGINE_CLI`）走同一段。
- 逐行讀取模式下，逾時、沒有輸出、呼叫端被取消、讀取函式失敗都走同一段結束程式：終止引擎，存下 stderr，再往外拋。
- `EngineTimeoutError` 多一個 `stalled` 屬性，分辨「總時間」與「沒有輸出」。
- `agent.main.main()` 帶 `timeout_graceful_shutdown=3`：停止訊號後 3 秒取消還在跑的工作。

不在本 change：切片的總時間上限（task 3）、取消的 API（task 4）。Launcher 啟動 agent 的命令列要加 `--timeout-graceful-shutdown 3`，在 Bundle-Launcher repo，尚未修改。

## Capabilities

### Modified Capabilities

- `engine-job-time-limits`：切片被終止時也保留引擎輸出；服務停止時不留下引擎程序。

## Impact

- `agent/sla_operations.py`、`agent/jobs.py`、`agent/main.py`
- 四個舊測試把「當機通報」的攔截點從 `agent.jobs` 改到 `agent.sla_operations`。
- API、狀態檔、切片輸出都不變。
