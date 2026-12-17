## 1. 時間上限

- [x] 1.1 測試：測試開關、抽殼 120 秒與 `JOB_TIMEOUT`、一鍵處理的抽殼步驟、切片無輸出被終止、持續有輸出不被終止
- [x] 1.2 `time_limit()` 與三個上限常數；支撐 300 秒；`generate_hollow` 帶上限
- [x] 1.3 `run_slicing` 的無輸出監看
- [x] 1.4 逾時一律寫 `JOB_TIMEOUT`（支撐、抽殼、一鍵處理、切片）

## 2. 重啟收尾與狀態查詢

- [x] 2.1 測試：`pending`／`processing` 變 `JOB_INTERRUPTED`、已結束的與壞檔不動、排隊中 job 查詢回 `pending`、兩個新代碼到達用戶端
- [x] 2.2 `interrupt_unfinished_jobs()`，由 `main.lifespan` 啟動時呼叫
- [x] 2.3 狀態查詢補上「已送出、排隊中」的分支

## 3. 代碼登錄

- [x] 3.1 `JOB_TIMEOUT`、`JOB_INTERRUPTED` 進 `agent/error_codes.py` 與 `agent/errors.py`
- [x] 3.2 `python -m agent.tools.error_codes --write`
- [x] 3.3 更新寫死舊規則的測試（上限 120、`SUPPORT_GENERATION_FAILED`、代碼總數、「抽殼與切片沒有上限」）

## 4. 驗收

- [x] 4.1 `pytest agent/tests` 全套（3 個既有紅燈與本 change 無關：`test_boolean_numpy_io`、`test_load_trimesh`、`test_prz_print_time`）
- [ ] 4.2 用真實引擎加測試開關觸發四種逾時（SQA 項目，見前端文件）
