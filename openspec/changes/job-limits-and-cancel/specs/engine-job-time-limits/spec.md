## ADDED Requirements

### Requirement: 請求等待中的計算有時間上限

壓字、產生底座（含邊界偵測與套用）、口掃偵測與模型種類確認、導板轉正、牙模的單一步驟（底部延伸、排液孔、蜂巢格）、把存放區的模型擺好寫出，SHALL 各自在上限表的時間內完成。超過時系統 MUST 結束計算程式與它啟動的引擎，並以 409 `JOB_TIMEOUT` 回覆請求。

#### Scenario: 壓字超過上限
- **WHEN** 壓字的計算超過 `BOOLEAN_TIMEOUT_SEC`
- **THEN** 計算程式被結束，請求回 409 `JOB_TIMEOUT`，該 job 的 `error_code` 為 `JOB_TIMEOUT`

#### Scenario: 測試開關
- **WHEN** `AGENT_TIME_LIMIT_OVERRIDE_SEC` 設為正數
- **THEN** 上限表的每一個上限都改用這個秒數

### Requirement: 切片有總時間上限

切片 SHALL 同時受「連續沒有輸出」與「總時間」兩個上限管。任一個到達時引擎 MUST 被結束，job 回報 `JOB_TIMEOUT`，錯誤訊息 SHALL 說明是哪一個。

#### Scenario: 一直有輸出但做不完的切片
- **WHEN** 切片引擎持續輸出，總時間超過 `SLICE_TOTAL_TIMEOUT_SEC`
- **THEN** 引擎被結束，job 為 `FAILED`、`error_code` 為 `JOB_TIMEOUT`，訊息不含「no progress」
