# ortho-process-outcomes Specification

## Purpose

定義一鍵處理各步驟的失敗原因與略過結果如何回報，包含挖空失敗、略過挖空、找不到鑽孔方向與檔案損毀。目標是讓前端分得出失敗、略過與成功。

## Requirements

### Requirement: 挖空失敗須區分原因

挖空失敗時，系統 SHALL 區分模型不封閉、模型太薄與其他原因。判斷 MUST 只在挖空失敗後執行。Prusa 與 Kuroshio 的結果 MUST 相同。

#### Scenario: 模型太薄
- **WHEN** 以 3 mm 的封閉方塊執行挖空，內部沒有空間
- **THEN** 錯誤碼為 `HOLLOW_MODEL_TOO_THIN`

#### Scenario: 模型有破洞
- **WHEN** 以底部開口的方塊執行挖空，且引擎失敗
- **THEN** 錯誤碼為 `HOLLOW_INVALID_MESH`

#### Scenario: 其他原因
- **WHEN** 挖空失敗，但不屬於以上兩種
- **THEN** 錯誤碼為 `HOLLOW_GENERATION_FAILED`

#### Scenario: 不封閉但挖空成功
- **WHEN** 模型不封閉，但引擎仍成功挖空
- **THEN** 工作成功，MUST NOT 因不封閉而失敗

### Requirement: 一鍵處理的內部步驟須保留具體錯誤碼

一鍵處理因布林運算失敗時，工作狀態 SHALL 帶出該步驟的錯誤碼，MUST NOT 退回 `JOB_FAILED`。

#### Scenario: 布林運算結果是空的
- **WHEN** `hex_wall_thickness` 為 200，布林運算後沒有剩餘網格
- **THEN** 錯誤碼為 `BOOLEAN_EMPTY_RESULT`

### Requirement: 略過挖空須回報

一鍵處理成功但未挖空時，工作 SHALL 維持 `COMPLETED`，並帶 `orthoOutcome: "ORTHO_HOLLOW_SKIPPED"`。有挖空時 MUST NOT 帶此欄位。除了挖空空間太矮的情況，輸出的模型 MUST 與本變更前相同。

#### Scenario: 挖空空間太窄
- **WHEN** 內部寬度不足，系統保留原模型
- **THEN** 工作為 `COMPLETED`，`orthoOutcome` 為 `ORTHO_HOLLOW_SKIPPED`

#### Scenario: 挖空空間太矮
- **WHEN** 挖空空間內的格子全部因高度不足而略過，或六角網格沒有產生任何格子
- **THEN** 系統保留原模型，工作為 `COMPLETED`，`orthoOutcome` 為 `ORTHO_HOLLOW_SKIPPED`
- **AND** MUST NOT 只挖掉邊緣的格子與排液通道

#### Scenario: 舊的工作狀態檔
- **WHEN** 讀取沒有 `orthoOutcome` 的 `status.json`
- **THEN** 讀取成功，視為沒有略過

### Requirement: 找不到鑽孔方向須回報

手術導板自動轉正找不到方向而未旋轉時，回應 SHALL 維持成功與原本的角度，並帶 `orientOutcome: "AUTO_ORIENT_NO_DRILL_AXIS"`。

#### Scenario: 以一般方塊當作手術導板
- **WHEN** 對沒有鑽孔的方塊執行手術導板自動轉正
- **THEN** 回應成功，角度為 `[0, 0, 0]`
- **AND** `orientOutcome` 為 `AUTO_ORIENT_NO_DRILL_AXIS`

#### Scenario: 模型本來就是正的
- **WHEN** 系統找到鑽孔方向，且計算出的角度為 0
- **THEN** 回應 MUST NOT 帶 `orientOutcome`

### Requirement: 檔案損毀須附原因

上傳檢查或模型分類因檔案無法讀取而回傳 `INVALID_MODEL` 時，若原因已知，`data.reason` SHALL 為 `BAD_HEADER`、`TRUNCATED` 或 `EMPTY` 之一。原因不明時 MUST 省略該欄位。底座端點與引擎回報的 `INVALID_MODEL` 不帶此欄位。

#### Scenario: 檔案不完整
- **WHEN** 上傳的 STL 比檔頭宣告的長度短
- **THEN** 錯誤碼為 `INVALID_MODEL`，`data.reason` 為 `TRUNCATED`
