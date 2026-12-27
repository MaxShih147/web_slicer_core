## ADDED Requirements

### Requirement: 支撐流程須保留引擎的模型與底座錯誤碼

支撐流程中，引擎回報 `INVALID_MODEL`、`MODEL_MESH_UNSLICEABLE` 或 `PAD_GENERATION_FAILED` 時，job 的 `error_code` SHALL 為該錯誤碼，MUST NOT 改成 `SUPPORT_GENERATION_FAILED`。

#### Scenario: 面積為零的模型
- **WHEN** 引擎對只有一個零面積三角形的模型回報 `INVALID_MODEL`
- **THEN** `error_code` 為 `INVALID_MODEL`

#### Scenario: 模型比一層還薄
- **WHEN** 引擎對厚度 0.01 mm 的薄片回報 `MODEL_MESH_UNSLICEABLE`
- **THEN** `error_code` 為 `MODEL_MESH_UNSLICEABLE`

#### Scenario: 底座失敗
- **WHEN** 引擎回報 `PAD_GENERATION_FAILED`
- **THEN** `error_code` 為 `PAD_GENERATION_FAILED`

### Requirement: 匯出支撐點失敗須記錄錯誤碼

匯出支撐點沒有產生檔案時，系統 SHALL 使用與產生支撐相同的規則找出原因，並把 `error_code`、`error_fields` 與 `error_values` 寫入 job。找不到原因時 SHALL 使用 `SUPPORT_GENERATION_FAILED`。有產生檔案時 SHALL 維持成功。

#### Scenario: 引擎說明原因
- **WHEN** 匯出支撐點沒有產生檔案，且引擎宣告 `MODEL_MESH_UNSLICEABLE`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `MODEL_MESH_UNSLICEABLE`

#### Scenario: 沒有檔案也沒有原因
- **WHEN** 匯出支撐點沒有產生檔案，輸出也沒有可辨識的原因
- **THEN** `error_code` 為 `SUPPORT_GENERATION_FAILED`

### Requirement: 支撐流程不檢查成型範圍

產生支撐與匯出支撐點時，呼叫端不提供印表機尺寸，設定中只有預設的 120 × 68 mm。系統 MUST NOT 用這個預設值要求引擎檢查成型範圍。

#### Scenario: 大型印表機的模型
- **WHEN** 以 130 mm 寬的模型產生支撐，呼叫端沒有提供印表機尺寸
- **THEN** 支撐正常產生，MUST NOT 回報 `MODEL_OUT_OF_BOUNDS`

## MODIFIED Requirements

### Requirement: 已知 validate 錯誤須歸因為具體 error code

當 `stderr` 命中已知的 `SLAPrint::validate()` 錯誤訊息時，系統 SHALL 將 job 標為 `FAILED` 並回傳對照表定義的具體 `error_code`。比對 MUST 在固定的英文語系下進行（validate 訊息為可翻譯字串）。

對照表 MUST 為支撐與切片共用的單一 `ENGINE_RULES`，MUST NOT 為支撐流程另行維護一份平行表。

#### Scenario: pinhead 直徑過大
- **WHEN** `stderr` 含 `Invalid pinhead diameter`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_HEAD_TOO_WIDE`，`retryable` 為 false

#### Scenario: head penetration 非法
- **WHEN** `stderr` 含 `Invalid Head penetration`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_HEAD_PENETRATION_INVALID`

#### Scenario: 抬升高度過低
- **WHEN** `stderr` 含 `Elevation is too low for object`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_ELEVATION_TOO_LOW`

#### Scenario: 缺少必要支撐點
- **WHEN** `stderr` 含 `Cannot proceed without support points`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_POINTS_REQUIRED`

#### Scenario: 支撐柱底與 pad 間隙衝突
- **WHEN** `stderr` 含支撐柱底部落於物件與 pad 間隙的訊息
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_PAD_GAP_CONFLICT`

#### Scenario: 底墊 brim 過小（本變更新增）
- **WHEN** `stderr` 含 `Pad brim size is too small`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `PAD_CONFIG_INVALID`
- **AND** MUST NOT 退化為 `SUPPORT_GENERATION_FAILED`

#### Scenario: 非支撐專屬的 validate 錯誤落 fallback
- **WHEN** `stderr` 含未被對照表指派專屬代碼的 validate 錯誤（如 `Disabling the 'Use tilt' function`）
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_GENERATION_FAILED`，並保留原始訊息
- **AND** 該訊息在規則表上 MUST 以 `fallback_by_design` 顯式標記

#### Scenario: 曝光時間超出範圍
- **WHEN** `stderr` 含 `xposition time is out of printer profile bounds`，或引擎宣告 `EXPOSURE_TIME_OUT_OF_RANGE`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `EXPOSURE_TIME_OUT_OF_RANGE`
- **AND** 引擎有回報數值時，status 帶出 `error_fields` 與 `error_values`
