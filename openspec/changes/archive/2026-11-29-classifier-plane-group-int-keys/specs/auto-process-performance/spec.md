## ADDED Requirements

### Requirement: FlatPlane 分組改整數鍵不得改變分類結果

`agent/model_classifier.py` 的 `large_outer_flat_plane_stats()` SHALL 以單一 int64 鍵分組三角形：法向量各分量 `rint(n × 100)`、平面偏移 `rint(offset / 0.2)`，打包後以 1D `np.unique` 分組。

「哪些三角形同組」SHALL 與本次變更前（numpy 2.5.2 的 `np.unique(keys_matrix, axis=0)`）完全相同，包括 `-0.0` 與 `0.0` 視為同一組。函式回傳的 `area_mm2`、`area_ratio`、`face_count`、`one_side`、`opposite_ratio`、`opposite_depth_mm` SHALL 與本次變更前相等。

法向量或偏移含 NaN 或 Inf，或打包後的鍵會超出 int64 範圍時，SHALL 改用本次變更前的 float 分組。

#### Scenario: 分組與 float 分組相同
- **WHEN** 對同一份 mesh，分別以整數鍵與本次變更前的 float `np.unique(axis=0)` 分組
- **THEN** 兩者的分組（每個三角形所屬的組）SHALL 一一對應
- **AND** `large_outer_flat_plane_stats()` 的回傳值 SHALL 相等

#### Scenario: 正負零同組
- **WHEN** 兩個三角形的量化法向量與偏移只差在某一分量是 `-0.0` 或 `0.0`
- **THEN** 兩個三角形 SHALL 在同一組

#### Scenario: 含非有限值時走舊路徑
- **WHEN** mesh 的某個三角形法向量或偏移為 NaN 或 Inf
- **THEN** 系統 SHALL 使用本次變更前的 float 分組，回傳值 SHALL 與本次變更前相等

#### Scenario: 真實牙科檔分類結果不變
- **WHEN** 對 `4_Resource/牙科模型檔/各模式基礎測試/` 的 13 個真實檔，分別在本次變更前後呼叫 `classify_dental_model` 與八種 target 的 `confirm_dental_model_type`
- **THEN** 每個檔案、每個 target 的結果 SHALL 相同
