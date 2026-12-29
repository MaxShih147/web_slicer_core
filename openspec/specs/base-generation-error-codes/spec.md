# base-generation-error-codes Specification

## Purpose

定義底座生成失敗時回報的具體錯誤碼，讓前端能說明原因與處理方式，並保證輪廓偵測成功時的行為不變。目標是不再把可以說明的失敗都回報成 INTERNAL_ERROR。

## Requirements

### Requirement: 底座生成須回報具體錯誤碼

底座的邊界偵測、平滑與生成端點，在失敗原因已知時 SHALL 回傳下表的錯誤碼，HTTP 狀態為 422，`retryable` 為 false。MUST NOT 回傳 `INTERNAL_ERROR`。

| 情況 | 錯誤碼 |
|---|---|
| 模型是空的或無法載入 | `INVALID_MODEL` |
| 找不到底座邊界 | `BASE_BOUNDARY_NOT_FOUND` |
| 模型轉正後開口消失 | `BASE_BOUNDARY_LOST_AFTER_ORIENT` |
| 其他已知的計算失敗 | `BASE_GENERATION_FAILED` |

程式錯誤等非預期例外 SHALL 維持 `INTERNAL_ERROR`。

#### Scenario: 空的模型
- **WHEN** 以沒有任何三角面的 STL 執行底座生成
- **THEN** 錯誤碼為 `INVALID_MODEL`

#### Scenario: 封閉的方塊
- **WHEN** 以六面封閉的方塊執行底座生成
- **THEN** 錯誤碼為 `BASE_BOUNDARY_NOT_FOUND`

#### Scenario: 轉正後開口消失
- **WHEN** 模型只有 0.00003 mm 的裂縫，轉正後找不到開口
- **THEN** 錯誤碼為 `BASE_BOUNDARY_LOST_AFTER_ORIENT`

#### Scenario: 邊界點數不同
- **WHEN** 原邊界有 3 個點，新邊界有 1 個點
- **THEN** 錯誤碼為 `BASE_GENERATION_FAILED`

#### Scenario: 平滑空的邊界
- **WHEN** 平滑端點收到空的邊界點清單
- **THEN** 錯誤碼為 `BASE_GENERATION_FAILED`

#### Scenario: 非預期例外
- **WHEN** 底座端點發生未分類的程式例外
- **THEN** 錯誤碼為 `INTERNAL_ERROR`

### Requirement: 邊界偵測成功的行為不變

只做邊界偵測時，若模型沒有邊界，系統 SHALL 維持既有的成功回應與空清單。

#### Scenario: 偵測封閉方塊
- **WHEN** 對封閉方塊只執行邊界偵測
- **THEN** 回應成功，邊界清單為空
