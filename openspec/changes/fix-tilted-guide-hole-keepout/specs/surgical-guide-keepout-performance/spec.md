## MODIFIED Requirements

### Requirement: 導板孔避讓與自動擺放結果不變

對已由 Surgical Guide 自動擺放擺正的導板，`drill_cylinders_for_keepout()` 回傳的圓柱（`center`、`axis`、`radius`、`length`）SHALL 與本次變更前相等。未擺正的導板可以多出圓柱，但變更前回傳的圓柱 SHALL 全部保留。`compute_auto_orientation_surg_guide_detail()` 的結果 SHALL 與本次變更前相等。

#### Scenario: 真實手術導板的圓柱不變
- **WHEN** 對 `4_Resource/牙科模型檔/各模式基礎測試/` 的手術導板檔，先自動擺正，再分別在本次變更前後呼叫 `drill_cylinders_for_keepout()`
- **THEN** 兩次回傳的圓柱清單 SHALL 相等

#### Scenario: 未擺正的導板只增不減
- **WHEN** 對傾斜的導板，分別在本次變更前後呼叫 `drill_cylinders_for_keepout()`
- **THEN** 變更前回傳的每個圓柱 SHALL 都出現在變更後的清單中

#### Scenario: 自動擺放結果不變
- **WHEN** 對同一份手術導板檔，分別在本次變更前後執行 Surgical Guide 自動擺放
- **THEN** 兩次的擺放結果 SHALL 相等

## ADDED Requirements

### Requirement: 尋找鑽孔方向不得重複前處理

尋找鑽孔方向時 SHALL 共用同一次焊接與 patch 結果，且同一個 patch 的掃描線判斷 SHALL 只執行一次。5M 面 binary STL 的導孔避讓 SHALL 在 `GUIDE_HOLE_KEEPOUT_TIMEOUT_SEC` 內完成，並在 `measurements.md` 記錄同一台機器上變更前後的時間。

#### Scenario: 前處理只執行一次
- **WHEN** 呼叫一次 `drill_cylinders_for_keepout()`
- **THEN** `_weld_and_build()` 與 `_grow_patches()` SHALL 各只執行一次

#### Scenario: 5M 面模型
- **WHEN** 對 5M 面 binary STL 執行導孔避讓
- **THEN** SHALL 在時間上限內完成，並記錄變更前後的時間
