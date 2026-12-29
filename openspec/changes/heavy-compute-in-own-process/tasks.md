## 1. 共用啟動模組

- [x] 1.1 `agent/compute_process.py`：`run_in_process`、待命程序、整組終止（POSIX killpg／Windows taskkill /T）、agent 被強制結束時自行結束、`AGENT_COMPUTE_INLINE` 退路
- [x] 1.2 `APIError` 可跨程序傳回
- [x] 1.3 agent 啟動時預熱一個待命程序

## 2. 第一批：一鍵處理

- [x] 2.1 整條管線在獨立程序執行，整體上限 240 秒，逾時回報 `JOB_TIMEOUT` 並保留步驟
- [x] 2.2 管線一開始就回報 `processing`（前置清理在 5M 口掃約 19 秒，原本一直顯示 `pending`）

## 3. 第二批

- [x] 3.1 避開導引孔階段（設定關閉時不啟動程序）
- [x] 3.2 布林運算（壓字）
- [x] 3.3 口掃偵測、模型類型確認、導板轉正
- [x] 3.4 邊界偵測、套用邊界、產生底座
- [x] 3.5 底座延伸、排液孔、蜂巢格

## 4. 驗證

- [x] 4.1 `pytest agent/tests`：新增 `test_compute_process.py`，更新 `test_job_time_limits.py`
- [x] 4.2 macOS 安裝版 Python 1.0.7.2 ＋ 出貨版引擎實測：回應時間、結果檔比對、逾時、服務關閉
- [x] 4.3 瀏覽器實測：匯入、一鍵處理
- [ ] 4.4 Windows 安裝版（精簡版 Python）實測
- [ ] 4.5 一鍵處理 240 秒上限由 PM 確認（task 3）

## 不在本 change

- 第三批（切片檔匯入解析、上傳寫檔）：先量測再決定
