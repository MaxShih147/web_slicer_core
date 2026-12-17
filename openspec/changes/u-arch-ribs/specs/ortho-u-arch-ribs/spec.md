## ADDED Requirements

### Requirement: U 型牙模以封閉距離 0 挖空

`run_ortho_pipeline()` 在 `_is_u_arch_from_low_sections()` 判定為 U 型時，SHALL 以 `hollowing_closing_distance = 0` 呼叫挖空，壁厚與品質 SHALL 沿用工作參數。

#### Scenario: U 型加底座產生連續中空
- **WHEN** 對 U 型加底座的牙模執行 ortho 一鍵處理
- **THEN** 挖空呼叫的封閉距離 SHALL 為 0
- **AND** 中空的主體 SHALL 是一整塊連續空間

### Requirement: U 型牙模的中空以 ±60° 斜牆分隔

U 型路徑 SHALL 在中空裡放斜牆取代蜂巢格：
- 俯視時，每道斜牆與其出發那一面牆的切線夾 60°（容差 ±4°），往前傾；相鄰兩道方向相反。
- 一道斜牆的終點到下一道的起點，沿牆面的距離 SHALL 為 min（斜牆長度, `hex_cell_radius`）。
- 斜牆 SHALL 留在中空範圍內，彼此不交叉。
- 牆厚 SHALL 為 `hex_wall_thickness`，高度涵蓋整個空腔。

#### Scenario: 斜牆角度與方向
- **WHEN** 對一條寬度一致的 U 形帶狀空間配置斜牆
- **THEN** 每道斜牆在一端與牆面切線夾 60° ± 4°
- **AND** 相鄰斜牆傾斜方向相反

#### Scenario: 斜牆間的空隙
- **WHEN** 帶狀空間寬 6 mm、`hex_cell_radius` 為 5 mm
- **THEN** 相鄰斜牆端點沿牆面的空隙中位數 SHALL 為 5 mm ± 1 mm

### Requirement: U 型牙模的排液比照蜂巢流程

U 型路徑 SHALL：
- 開底：中空底部延伸到平台以下，與蜂巢流程相同。
- 每道斜牆在平台高度打一個水平排液孔，半徑 `drain_hole_radius`。
- 外殼側壁排液孔最多 12 個、間距至少 6 mm，不打在斜牆上；從上往下看，孔的軸線垂直於外殼在出口處的表面。

#### Scenario: 斜牆底部有排液孔
- **WHEN** U 型路徑完成
- **THEN** 每道斜牆中點在平台上方 0.5 mm 處 SHALL 是空的，在空腔中段 SHALL 是實心

#### Scenario: 側壁排液孔垂直外殼
- **WHEN** 外殼是圓弧形的 U 型
- **THEN** 每個側壁排液孔的軸線與出口處的徑向夾角 SHALL 不超過 3°

#### Scenario: 結果是一整塊
- **WHEN** U 型路徑完成
- **THEN** 結果中與外殼相連的主體 SHALL 包含所有斜牆

### Requirement: U 型路徑無法處理時回傳原模型

挖空失敗、中空為空、放不下斜牆或斜牆幾何失敗時，U 型路徑 SHALL 以 `_complete_as_no_hollow()` 回傳清理後的原模型，工作狀態 SHALL 為 completed。

#### Scenario: 沒有底座的口掃檔
- **WHEN** U 型判定成立，但挖空引擎回報 `interior mesh is empty`
- **THEN** `ortho_result.stl` SHALL 與 `model_clean.stl` 逐位元相同
- **AND** 工作狀態 SHALL 為 completed

### Requirement: 非 U 型模型結果不變

非 U 型模型的 ortho 一鍵處理結果 SHALL 與本變更前逐位元相同。

#### Scenario: 實心底座模型
- **WHEN** 對實心底座模型，以同一個挖空引擎分別在本變更前後執行 ortho 一鍵處理
- **THEN** 兩次的 `ortho_result.stl` SHALL 逐位元相同
