## Why

agent 用一個 Python 程序回答所有請求。不經過引擎的重計算（一鍵處理第 2–10 步、壓字、口掃偵測、導板轉正、避開導引孔、底座）在這個程序裡執行。一鍵處理直接佔住事件迴圈：5M 口掃時所有查詢停 19.8 秒。其他計算在背景執行緒，仍與查詢搶直譯器（10M 導板支撐時查詢停 23.7 秒）。這些計算一旦開始就無法結束：避開導引孔的 660 秒上限只放掉佇列，執行緒會跑到結束。

來源：《後端一溝通與排隊執行清單》task 2。

## What Changes

- 新增 `agent/compute_process.py`：`run_in_process(fn, *args, timeout_sec=...)`。計算在獨立程序執行；逾時、呼叫端被取消、agent 結束時，程序與它啟動的引擎一起被終止。
- 一個待命程序預先載入重函式庫，呼叫不用每次付約 1 秒的 import。
- 搬進獨立程序：
  - 一鍵處理整條管線（含抽殼引擎步驟）。新增整體上限 240 秒，逾時回報 `JOB_TIMEOUT`。
  - 避開導引孔階段（原有 660 秒上限不變，現在會真的終止計算）。只有設定開啟時才啟動程序。
  - 布林運算（壓字）、口掃偵測、模型類型確認、導板轉正、邊界偵測、套用邊界、產生底座、底座延伸、排液孔、蜂巢格。
- 退路：環境變數 `AGENT_COMPUTE_INLINE=1` 回到 agent 程序內的執行緒。
- `APIError` 可以跨程序傳回，錯誤代碼不變。

不在本 change：新的時間上限（一鍵處理以外，task 3）、取消（task 4）、切片檔匯入解析與上傳寫檔（task 2 第三批，先量測）。

## Capabilities

### New Capabilities

- `compute-process`：重計算在獨立程序執行的行為、終止、待命程序、退路。

## Impact

- `agent/compute_process.py`（新）、`agent/ortho_pipeline.py`、`agent/sla_operations.py`、`agent/api_v2.py`、`agent/main.py`、`agent/errors.py`。
- API 路徑、請求與回應格式不變；前端不用改。
- 記憶體：待命程序常駐約 135 MB（macOS 安裝版實測）。
- Windows 安裝版（精簡版 Python）尚未實測；spawn 會把 `sys.path` 交給子程序。
