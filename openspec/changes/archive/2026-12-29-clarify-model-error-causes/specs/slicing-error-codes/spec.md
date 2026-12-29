## ADDED Requirements

### Requirement: 切片須把有效的成型範圍交給引擎

切片時，系統 SHALL 把印表機的寬與高寫成四個角的外框：`bed_shape = 0x0,寬x0,寬x高,0x高`。引擎 SHALL 能用它檢查模型是否在成型範圍內。模型在範圍內時，切片結果 MUST NOT 因此改變。

#### Scenario: 模型超出成型範圍
- **WHEN** 印表機寬 120 mm，切片的模型寬 130 mm
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `MODEL_OUT_OF_BOUNDS`
- **AND** MUST NOT 切掉超出的部分後回報成功

#### Scenario: 模型剛好貼齊邊界
- **WHEN** 印表機為 120 × 68 mm，模型也是 120 × 68 mm 並置中
- **THEN** 切片成功
