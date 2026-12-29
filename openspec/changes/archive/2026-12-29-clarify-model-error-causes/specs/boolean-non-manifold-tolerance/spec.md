## MODIFIED Requirements

### Requirement: `boolean_operation()` 回傳型別

`boolean_operation()` 的回傳型別 SHALL 為 `tuple[bool, Optional[str], Optional[str]]`，格式為 `(success, error_message, error_code)`。成功路徑 SHALL 回傳 `(True, None, None)`。主模型（mesh_a）無法修復時為 `"BOOLEAN_INVALID_MESH"`；第二個模型（mesh_b，例如文字或加強桿）無法修復時為 `"BOOLEAN_TOOL_MESH_INVALID"`；運算完成但結果沒有任何面時為 `"BOOLEAN_EMPTY_RESULT"`。兩個模型都無法修復時，SHALL 回報主模型。

#### Scenario: 成功時回傳三元素 tuple
- **WHEN** 布林運算完成並成功匯出結果 STL
- **THEN** `boolean_operation()` SHALL 回傳 `(True, None, None)`

#### Scenario: 幾何問題無法修復時回傳 BOOLEAN_INVALID_MESH
- **WHEN** 修補序列後 mesh_a 仍無效，或防禦性核查發現 mesh_a 的 Manifold 無效
- **THEN** 回傳的第三元素 `error_code` SHALL 為 `"BOOLEAN_INVALID_MESH"`

#### Scenario: 其他失敗路徑的 error_code 為 None
- **WHEN** 失敗原因為 trimesh 未安裝、退化面清理後無 faces、未知 operation 或未預期例外
- **THEN** 回傳的第三元素 `error_code` SHALL 為 `None`

#### Scenario: 布林結果是空的
- **WHEN** 從小方塊減去能完全包住它的大方塊
- **THEN** 回傳的第三元素 `error_code` SHALL 為 `"BOOLEAN_EMPTY_RESULT"`

### Requirement: 修補後必須驗證 Manifold 有效性再進行布林運算

修補序列執行後，系統 SHALL 重試 Manifold 轉換並以 `_is_valid_manifold()` 核查，任一網格仍無效時 SHALL 提前回傳失敗，MUST NOT 讓無效 Manifold 進入布林運算。

#### Scenario: mesh_a 修補後仍無效時提前失敗
- **WHEN** 修補序列完成後 `_is_valid_manifold(man_a)` 為 False
- **THEN** 系統 SHALL 回傳 `(False, "mesh_a repair failed: still invalid after repair", "BOOLEAN_INVALID_MESH")`

#### Scenario: mesh_b 修補後仍無效時提前失敗
- **WHEN** 修補序列完成後 `_is_valid_manifold(man_b)` 為 False
- **THEN** 系統 SHALL 回傳 `(False, "mesh_b repair failed: still invalid after repair", "BOOLEAN_TOOL_MESH_INVALID")`

#### Scenario: 布林運算前的防禦性核查
- **WHEN** 任何路徑的 Manifold 在進入布林運算前被偵測為無效
- **THEN** 系統 SHALL 提前回傳失敗，MUST NOT 執行布林運算
- **AND** mesh_a 無效時 `error_code` SHALL 為 `"BOOLEAN_INVALID_MESH"`，只有 mesh_b 無效時 SHALL 為 `"BOOLEAN_TOOL_MESH_INVALID"`
