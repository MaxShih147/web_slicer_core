# agent-error-response-hygiene Specification

## Purpose

定義 agent 錯誤回應的邊界：回應只帶 agent 自己寫的文字與可追溯的 `traceId`，原始錯誤文字只留在使用者的電腦上。

## Requirements

### Requirement: 錯誤回應只含 agent 自己寫的文字

agent 的所有錯誤回應、工作狀態與批次結果中的錯誤文字 MUST 由 agent 自己撰寫，MUST NOT 含切片引擎的 stdout／stderr 原文或程式例外的字串。

錯誤文字 MAY 指出請求中的欄位名稱與參數值。`code`、HTTP status、`retryable`、`fields`、`values`、`reason` 與 `errors` MUST NOT 因本需求改變。

#### Scenario: 未預期的例外

- **WHEN** 處理請求時發生未預期的例外，例外訊息含檔案路徑
- **THEN** 回應的 `code` 為 `INTERNAL_ERROR`
- **AND** 回應 MUST NOT 含例外訊息的任何部分

#### Scenario: 引擎失敗但無法分類

- **WHEN** 引擎失敗，且輸出沒有命中任何已知標記
- **THEN** 工作的 `code` 為 `JOB_FAILED`
- **AND** 回應 MUST NOT 含引擎輸出的任何部分

#### Scenario: 一鍵批次中有一項失敗

- **WHEN** 批次中的一項因引擎錯誤或例外而失敗
- **THEN** 該項仍帶有錯誤碼
- **AND** 該項的錯誤文字 MUST NOT 含引擎輸出或例外字串

#### Scenario: agent 知道的原因仍會說明

- **WHEN** 工作因超過時限而被 agent 終止
- **THEN** 錯誤文字說明工作因超過時限而終止

#### Scenario: 參數驗證錯誤

- **WHEN** 請求的參數超出允許範圍
- **THEN** 回應仍指出是哪個欄位，與修改前相同

### Requirement: traceId 能找到本機的原始錯誤

每個錯誤回應的 `traceId` MUST 能在使用者的電腦上找到該次失敗的原始文字。工作的原始文字 MUST 存在該工作的資料夾，其他錯誤 MUST 寫入 agent log。

同一次工作失敗 MUST 只有一個 `traceId`，重複查詢或 agent 重新啟動後 MUST 維持不變。

#### Scenario: 重複查詢失敗的工作

- **WHEN** 前端連續兩次查詢同一個失敗的工作
- **THEN** 兩次回應的 `traceId` 相同

#### Scenario: 用 traceId 追查工作失敗

- **WHEN** 使用者回報工作編號與 `traceId`
- **THEN** 該工作的資料夾中有相同的 `traceId` 與完整的原始錯誤

#### Scenario: 用 traceId 追查非工作錯誤

- **WHEN** 端點因未預期的例外回傳 `INTERNAL_ERROR`
- **THEN** agent log 中有相同的 `traceId`、請求路徑與完整的例外內容

#### Scenario: 舊版留下的失敗工作

- **WHEN** 查詢一個舊版 agent 寫下、沒有 `traceId` 的失敗工作
- **THEN** 回應 MUST NOT 含舊紀錄中的錯誤文字
- **AND** 原始文字仍保留在該工作的資料夾
- **AND** 之後的查詢都得到相同的 `traceId`

### Requirement: API 文件頁預設關閉

agent MUST 預設不提供 `/docs`、`/redoc` 與 `/openapi.json`。只有在明確設定開發用的環境變數時才 MAY 提供。

#### Scenario: 使用者開啟文件頁

- **WHEN** 未設定環境變數，並以瀏覽器開啟這三個路徑之一
- **THEN** 回應為 404

#### Scenario: 開發者開啟文件頁

- **WHEN** 以 `AGENT_ENABLE_API_DOCS=1` 啟動 agent
- **THEN** 三個路徑都回 200
