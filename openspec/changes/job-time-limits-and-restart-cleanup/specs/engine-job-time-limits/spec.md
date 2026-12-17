## ADDED Requirements

### Requirement: 佇列工作超過時間上限須終止並以 JOB_TIMEOUT 回報

進入引擎佇列的工作 SHALL 有時間上限：

| 工作 | 上限 | 計時方式 |
|---|---|---|
| 支撐生成 | 300 秒 | 引擎子程序啟動起算 |
| 抽殼（`generate-hollow`，以及一鍵處理的抽殼步驟） | 120 秒 | 引擎子程序啟動起算 |
| 切片 | 120 秒 | 引擎連續沒有任何 stdout 輸出的時間 |

超過上限時：

- 系統 SHALL 強制終止該子程序，並等待它結束、回收其輸出管線，MUST NOT 留下仍在執行的引擎程序。
- 若程序在判定逾時與終止之間已自行結束，系統 MUST NOT 因此拋出例外。
- job 狀態 SHALL 為 `FAILED`，`error_code` 為 `JOB_TIMEOUT`，錯誤訊息 MUST 說明引擎因超過時限而被終止。
- 這次終止 MUST NOT 被當成引擎當機通報給 Launcher。
- 該 job 結束後，引擎佇列 SHALL 立即可以執行下一個工作。

切片 MUST NOT 有總時間上限。切割、匯出支撐點與 `slice_model` MUST NOT 被加上逾時。

#### Scenario: 支撐引擎卡住超過 300 秒
- **WHEN** 支撐生成的引擎子程序啟動後超過 300 秒沒有結束
- **THEN** 該子程序被終止，job 為 `FAILED`，`error_code` 為 `JOB_TIMEOUT`

#### Scenario: 抽殼引擎卡住超過 120 秒
- **WHEN** 抽殼的引擎子程序啟動後超過 120 秒沒有結束
- **THEN** 該子程序被終止，job 為 `FAILED`，`error_code` 為 `JOB_TIMEOUT`

#### Scenario: 一鍵處理的抽殼步驟逾時
- **WHEN** 一鍵處理的抽殼步驟因逾時被終止
- **THEN** 該 job 為 `failed`，`error_code` 為 `JOB_TIMEOUT`

#### Scenario: 切片引擎不再輸出
- **WHEN** 切片引擎連續 120 秒沒有任何 stdout 輸出
- **THEN** 引擎被終止，job 為 `FAILED`，`error_code` 為 `JOB_TIMEOUT`
- **AND** 該 job 的進度紀錄被清除

#### Scenario: 切片持續有輸出
- **WHEN** 切片總時間超過 120 秒，但引擎每次沉默都短於 120 秒
- **THEN** 系統 MUST NOT 終止它

#### Scenario: 後續工作不再被卡住
- **GIVEN** 工作 A 的引擎卡住，工作 B 在佇列中等待
- **WHEN** 工作 A 因逾時被終止
- **THEN** 工作 B 接著開始執行
- **AND** 任何時刻同時執行中的引擎工作 MUST NOT 超過一個

### Requirement: 測試開關可以取代所有時間上限

環境變數 `AGENT_TIME_LIMIT_OVERRIDE_SEC` 為正數時，系統 SHALL 用它（秒）取代上一個要求的所有上限。沒有設定、不是數字、或不大於 0 時，系統 SHALL 使用預設上限。

#### Scenario: 開關設成 5
- **WHEN** `AGENT_TIME_LIMIT_OVERRIDE_SEC=5`
- **THEN** 支撐、抽殼的上限與切片的無輸出上限都是 5 秒

#### Scenario: 開關的值不能用
- **WHEN** 開關是空字串、`abc`、`0`、負數或 `nan`
- **THEN** 所有上限維持預設值

### Requirement: agent 啟動時須把未完成的 job 標成 JOB_INTERRUPTED

agent 啟動時，對 jobs 目錄下每一個 `status.json` 為 `pending` 或 `processing` 的 job，系統 SHALL 把狀態改成 `failed`，`error_code` 改成 `JOB_INTERRUPTED`。其餘欄位 MUST 保留。已經是 `completed` 或 `failed` 的 job，以及讀不出來的 `status.json`，MUST NOT 被改動。`JOB_INTERRUPTED` SHALL 為 retryable。

#### Scenario: 重啟前有等待中與處理中的 job
- **GIVEN** 一個 job 是 `pending`，另一個是 `processing` 且 `has_support_mesh` 為 true
- **WHEN** agent 啟動
- **THEN** 兩個 job 都是 `failed`，`error_code` 為 `JOB_INTERRUPTED`
- **AND** 第二個 job 的 `has_support_mesh` 仍為 true

#### Scenario: 已結束的 job 與壞檔
- **WHEN** agent 啟動
- **THEN** `completed`、`failed` 的 job 與內容不是合法 JSON 的 `status.json` 都維持原樣

### Requirement: 已送出並在佇列等待的 job 查詢結果為 pending

`GET /api/v2/slices/{job_id}` 對「job 目錄存在、`status.json` 為 `pending`、且不在記憶體的待執行表」的 job SHALL 回 `success: true` 與 `status: "pending"`，MUST NOT 回 `JOB_NOT_FOUND`。

#### Scenario: 切片排在另一個工作後面
- **GIVEN** 切片 job 已呼叫 `execute`，但引擎佇列正在執行另一個工作
- **WHEN** 用戶端查詢該 job
- **THEN** 回應為 `success: true`，`status` 為 `pending`
