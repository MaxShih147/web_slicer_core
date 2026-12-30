# Tasks

## 1. 公開文字與原始文字分開

- [x] 1.1 確認沒有程式依賴 `message` 的內容做判斷（`dev-interface` 只拿來顯示，DS-Online 不使用）；搜尋 `tools` 與其他呼叫 agent 的腳本，把結果記在本檔
  - 結果：沒有。`tools`、`scripts`、`agent/tools` 都不讀錯誤文字；DS-Online 的 `przImportService` 只把 PRZ 的 `detail` 寫進 console
- [x] 1.2 先寫會失敗的測試：以標記字串當作例外訊息與引擎輸出，觸發 design 途徑表的每一列，確認回應不含該字串（D5）
- [x] 1.3 `errors.py`：`APIError` 分成 `message` 與 `log_detail`，錯誤工廠使用預設文字；以單元測試確認每個錯誤碼的 `code`、HTTP status、`retryable` 與修改前相同
- [x] 1.4 `jobs.py` 的 `write_job_status()` 新增 `error_detail`，並更新所有寫入失敗狀態的位置；確認 1.2 的工作失敗與狀態查詢測試通過
- [x] 1.5 `sla_operations.py`、`slicing_classifier.py`、`support_classifier.py`：原文只進 `error_detail`（由 `jobs.py` 寫入，這三個檔案不用改）；既有的分類測試與字串契約測試全部通過，錯誤碼不變
- [x] 1.6 `api_v2.py` 的 12 處 `internal_error(str(exc))`、`auto_process.py` 的批次訊息，以及 v1 的 `HTTPException`：改用固定文字；確認 1.2 的測試全部通過
- [x] 1.7 更新比對原文的既有測試，改為比對 `code` 或 `error_detail`；完整 agent 測試沒有新增失敗

## 2. traceId 對得回本機紀錄

- [x] 2.1 失敗時產生 `trace_id` 並寫入 `status.json`，查詢時沿用；測試連續查詢兩次得到相同的值
- [x] 2.2 `APIError.__reduce__` 帶上 `trace_id` 與 `log_detail`；測試從運算子行程傳回後兩者不變
- [x] 2.3 `global_exception_handler` 改用 agent logger 記錄 `traceId`、路徑與 traceback，移除 `boolean_error.log`；測試 log 內有回應中的 `traceId`
- [x] 2.4 v2 端點自行攔截的例外也以同樣方式記錄；測試至少一個端點
- [x] 2.5 讀取沒有 `trace_id` 的舊 `status.json`（D3）；測試不送出舊的 `error`、原文移到 `error_detail`，且第二次查詢的 `traceId` 不變
- [x] 2.6 README 加上「用 traceId 查原始錯誤」的步驟；照步驟實際查到一次工作失敗與一次非工作錯誤

## 3. API 文件頁

- [x] 3.1 `/docs`、`/redoc`、`/openapi.json` 預設關閉，`AGENT_ENABLE_API_DOCS=1` 時開啟；測試兩種情況分別回 404 與 200
- [x] 3.2 更新 `README.md` 的 API Docs 一列；照說明啟動後能打開 `/docs`

## 4. 整體驗證

- [x] 4.1 DS-Online 接上修改後的 agent，各觸發一次切片、支撐與一鍵處理失敗：畫面文字與修改前相同，DevTools 的回應不含原文，且能用 `traceId` 在本機找到原文
  - 結果（2026-12-30）：以 1.0.8 的 DS-Online 在 Chrome 分別接修改前、後的 agent，用必定失敗的假引擎觸發；切片、支撐、一鍵處理（Dental Model 與咬合板）的繁中畫面文字都相同，回應不含原文，`traceId` 在 `status.json` 都找得到原文。帳號、樹脂與檔案庫為模擬資料
- [x] 4.2 `openspec validate agent-error-response-hygiene --strict` 通過
