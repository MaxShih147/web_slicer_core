## ADDED Requirements

### Requirement: 參數錯誤回應須帶欄位與數值

參數規則擋下請求並回傳 422 時，回應的 `data` SHALL 帶 `fields`（出問題的欄位名）與 `values`（目前值與算出的門檻）。鍵名 MUST 與引擎回報同一錯誤碼時相同，讓前端共用一套文案。沒有數值的規則 MUST 省略 `values`。

此需求適用於 `PUT /api/v2/slices/{job_id}/config`、`/execute`、`/generate-supports`、`/export-support-points` 與 `/generate-hollow`。

#### Scenario: 抬升高度不足
- **WHEN** 以 `support_object_elevation` 為 0.5 呼叫 `PUT /api/v2/slices/{job_id}/config`
- **THEN** 回應 HTTP 422，錯誤碼為 `SUPPORT_ELEVATION_TOO_LOW`
- **AND** `data.fields` 含 `support_object_elevation`
- **AND** `data.values` 含目前值與最小值

#### Scenario: 底墊斜度不合
- **WHEN** 以 `pad_wall_slope` 為 50 存設定，且計算出的最小斜度較大
- **THEN** 錯誤碼為 `PAD_CONFIG_INVALID`
- **AND** `data.values` 含目前斜度與最小斜度

#### Scenario: 接觸點過大或穿透過深
- **WHEN** 設定違反 `SUPPORT_HEAD_TOO_WIDE` 或 `SUPPORT_HEAD_PENETRATION_INVALID`
- **THEN** `data.fields` 含造成問題的欄位

#### Scenario: 底座安全距離不足
- **WHEN** 底座安全距離小於或等於底墊物件間隙
- **THEN** 錯誤碼為 `SUPPORT_PAD_GAP_CONFLICT`，`data.values` 含兩個數值

### Requirement: 設定與請求欄位錯誤須帶欄位名

回傳 `CONFIG_VALIDATION_ERROR` 或 `VALIDATION_ERROR` 時，若已知是哪個欄位造成，`data.fields` SHALL 列出該欄位名，讓前端顯示對應的畫面名稱。不知道欄位時 MUST 省略 `fields`。

#### Scenario: 設定值超出範圍
- **WHEN** 以 `pad_wall_slope` 為 10 存設定
- **THEN** 錯誤碼為 `CONFIG_VALIDATION_ERROR`，`data.fields` 為 `["pad_wall_slope"]`

#### Scenario: 請求欄位無效
- **WHEN** 以不存在的 `target_type` 確認模型類型
- **THEN** 錯誤碼為 `VALIDATION_ERROR`，`data.fields` 為 `["target_type"]`
