## ADDED Requirements

### Requirement: 重計算須在獨立程序執行

下列計算 SHALL 在 agent 以外的獨立程序執行：一鍵處理管線、避開導引孔階段、布林運算、口掃偵測、模型類型確認、導板轉正、邊界偵測、套用邊界、產生底座、底座延伸、排液孔、蜂巢格。

- 計算進行中，agent SHALL 持續回應其他請求。
- 計算的結果與錯誤代碼 MUST 與在 agent 程序內執行時相同。
- 避開導引孔的設定關閉時，支撐生成 MUST NOT 為此啟動獨立程序。

#### Scenario: 一鍵處理進行中查詢仍有回應
- **WHEN** 5M 口掃的一鍵處理正在執行，另一個連線每 100 毫秒查詢一次
- **THEN** 每一次查詢都在 1 秒內得到回應

#### Scenario: 計算中的錯誤保留代碼
- **WHEN** 上傳的 STL 無法讀取，口掃偵測在獨立程序內失敗
- **THEN** 回應的代碼是 `INVALID_MODEL`

### Requirement: 獨立程序可被終止且不留下子程序

- 超過 `timeout_sec` 時，系統 SHALL 終止獨立程序以及它啟動的所有程序（包含引擎），並拋出 `EngineTimeoutError`。
- 呼叫端被取消或 agent 結束時，系統 SHALL 同樣終止它們。
- 獨立程序沒有回傳結果就結束時，系統 SHALL 回報失敗，MUST NOT 無限等待。

#### Scenario: 一鍵處理超過上限
- **WHEN** 一鍵處理執行超過 240 秒（或測試開關 `AGENT_TIME_LIMIT_OVERRIDE_SEC` 指定的秒數）
- **THEN** 計算程序與引擎被終止，job 為 `FAILED`，`error_code` 為 `JOB_TIMEOUT`，已回報的步驟保留，佇列立即執行下一個工作

#### Scenario: 避開導引孔超過上限
- **WHEN** 避開導引孔階段執行超過 660 秒
- **THEN** 計算程序被終止，job 為 `FAILED`，`error_code` 為 `JOB_TIMEOUT`

### Requirement: 待命程序與退路

- agent 啟動後 SHALL 有一個已載入重函式庫的待命程序；它被使用後 SHALL 立即補上下一個。
- 環境變數 `AGENT_COMPUTE_INLINE=1` 時，計算 SHALL 回到 agent 程序內的執行緒，MUST NOT 啟動獨立程序。

#### Scenario: 退路開啟
- **WHEN** `AGENT_COMPUTE_INLINE=1`
- **THEN** 計算在 agent 程序內完成，結果相同
