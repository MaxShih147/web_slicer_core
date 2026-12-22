## 1. 上限（task 3）

- [x] 1.1 上限表新增七個常數，`AGENT_TIME_LIMIT_OVERRIDE_SEC` 一併取代
- [x] 1.2 請求等待中的計算經 `_compute` 帶上限執行，超過回 409 `JOB_TIMEOUT`
- [x] 1.3 壓字帶上限，job 狀態寫 `JOB_TIMEOUT`
- [x] 1.4 切片加總時間上限，訊息分辨「總時間」與「沒有輸出」

## 2. 取消（task 4）

- [x] 2.1 `EngineJobQueue.cancel`：排隊中離開隊伍，處理中結束引擎或計算程式
- [x] 2.2 `mark_job_cancelled` 與錯誤代碼 `JOB_CANCELLED`，文件由產生器重寫
- [x] 2.3 `POST /api/v2/slices/{job_id}/cancel`，`capabilities` 加 `job_cancel_v1`
- [x] 2.4 一鍵處理整串工作：完成的保留，其餘回報 `JOB_CANCELLED`；用子工作編號取消也結束整串
- [x] 2.5 沒有頁面查詢超過 120 秒的排隊工作不執行（切片除外）
- [x] 2.6 呼叫端斷線時結束請求等待中的計算（監看請求的 `receive`，不用 `is_disconnected()`）

## 3. 驗證

- [x] 3.1 `pytest agent/tests`：只剩基線的 2 個失敗
- [x] 3.2 真實服務＋出貨版引擎：七個情境（每種工作完成、每種工作逾時、取消切片、壓字呼叫端離開、取消排隊中、取消一鍵處理、沒人等的工作不執行）
- [x] 3.3 與改動前的程式對照
- [ ] 3.4 重新打包 Local Agent 後手動驗收
- [ ] 3.5 Windows
- [ ] 3.6 確認數值：切片總時間 1800 秒、沒人等的門檻 120 秒
