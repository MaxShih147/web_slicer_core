## ADDED Requirements

### Requirement: 取消排隊中或處理中的工作

系統 SHALL 提供 `POST /api/v2/slices/{job_id}/cancel`。

- 工作在隊伍中等待時：它 MUST 離開隊伍，其他工作的順序不變。
- 工作正在執行時：它的引擎或計算程式 MUST 被結束，隊伍的下一個工作 SHALL 接著開始。
- 回覆時工作 MUST 已經結束。`data.cancelled` 為 true。
- 被取消的工作狀態 SHALL 為 `failed`、`error_code` 為 `JOB_CANCELLED`。它已經產生的檔案保留。
- 工作不在隊伍中（沒有送出，或已經結束）時，`data.cancelled` 為 false，狀態 MUST NOT 被改動。
- 工作不存在時回 `JOB_NOT_FOUND`。

#### Scenario: 取消排隊中的工作
- **WHEN** A 正在執行，B、C、D 依序等待，C 被取消
- **THEN** C 回報 `JOB_CANCELLED` 且從未啟動引擎，B 與 D 仍依序執行

#### Scenario: 取消處理中的工作
- **WHEN** 正在產生支撐的工作被取消
- **THEN** 引擎與計算程式被結束，工作回報 `JOB_CANCELLED`，下一個工作開始

### Requirement: 取消一鍵處理的整串工作

一鍵處理的整串工作被取消時，已完成的模型 SHALL 保留結果。正在處理的模型與還沒開始的模型 SHALL 在 `autoProcess.items` 以 `failed`、`code: JOB_CANCELLED` 回報。正在處理的那一顆的子工作也 SHALL 回報 `JOB_CANCELLED`。

取消請求帶的是整串工作的編號，或是其中一顆模型的子工作編號，結果 MUST 相同：整串結束。

#### Scenario: 用子工作的編號取消
- **WHEN** 第一顆處理中，取消請求帶的是這一顆的子工作編號
- **THEN** 整串工作回報 `JOB_CANCELLED`，`data.cancelled` 為 true

#### Scenario: 第二顆處理中取消
- **WHEN** 三顆模型的整串工作在第二顆處理中被取消
- **THEN** 第一顆的子工作維持 `completed`，第二、三顆為 `JOB_CANCELLED`，隊伍的下一個工作開始

### Requirement: 沒有頁面在等的工作不執行

排隊中的工作輪到時，如果已經超過 120 秒沒有任何狀態查詢，系統 SHALL 不執行它，並回報 `JOB_CANCELLED`。切片 MUST NOT 受這條規則影響。

#### Scenario: 頁面已經不在
- **WHEN** 產生支撐的工作排隊超過 120 秒，期間沒有狀態查詢
- **THEN** 輪到它時不啟動引擎，狀態為 `JOB_CANCELLED`

#### Scenario: 切片
- **WHEN** 切片排隊超過 120 秒，期間沒有狀態查詢
- **THEN** 輪到它時照常執行

### Requirement: 呼叫端離開時結束請求等待中的計算

壓字、底座、口掃偵測、導板轉正等由請求等待結果的計算，呼叫端斷線時系統 SHALL 結束計算程式。偵測方式 MUST 在來源檢查（`OriginWriteGuardMiddleware`）之後仍然有效。

#### Scenario: 壓字進行中關閉分頁
- **WHEN** 壓字的請求在計算中斷線
- **THEN** 計算程式在約 1 秒內被結束，該 job 的 `error_code` 為 `JOB_CANCELLED`
