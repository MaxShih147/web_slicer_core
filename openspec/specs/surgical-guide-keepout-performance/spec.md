# surgical-guide-keepout-performance Specification

## Purpose
TBD - created by archiving change guide-hole-keepout-perf. Update Purpose after archive.
## Requirements
### Requirement: 導板孔偵測的 mesh 前處理加速不得改變中間結果

`agent/auto_orient_surg_guide.py` 的 `_weld_and_build()` 改用 numpy 實作頂點焊接與邊對照表時，SHALL 產生與本次變更前逐元素相同的結果：
- `rep_of_vertex`（每個頂點的代表頂點，代表點為該量化格中索引最小的頂點）。
- 焊接後的三角形索引 `fi`。
- 相鄰表：每個三角形的相鄰三角形清單，內容與順序都相同。每條邊只配對前兩個使用它的三角形。

`_grow_patches()` 產生的每個 patch 的三角形清單 SHALL 內容與順序都相同。

#### Scenario: 焊接結果相同
- **WHEN** 對同一份 mesh，分別以本次變更前後的 `_weld_and_build()` 處理
- **THEN** 兩者的 `rep_of_vertex` 與 `fi` SHALL 逐元素相等

#### Scenario: 相鄰表順序相同
- **WHEN** 對含非流形邊（3 個以上三角形共用）的 mesh，分別以本次變更前後的 `_weld_and_build()` 處理
- **THEN** 每個三角形的相鄰清單 SHALL 內容與順序相等

#### Scenario: patch 相同
- **WHEN** 對同一份 mesh，分別以本次變更前後的流程執行 `_grow_patches()`
- **THEN** patch 數量、每個 patch 的三角形清單（含順序）SHALL 相等

### Requirement: 導板孔避讓與自動擺放結果不變

`drill_cylinders_for_keepout()` 回傳的圓柱（`center`、`axis`、`radius`、`length`）SHALL 與本次變更前相等。`compute_auto_orientation_surg_guide_detail()` 的結果 SHALL 與本次變更前相等。

#### Scenario: 真實手術導板的圓柱不變
- **WHEN** 對 `4_Resource/牙科模型檔/各模式基礎測試/` 的手術導板檔，分別在本次變更前後呼叫 `drill_cylinders_for_keepout()`
- **THEN** 兩次回傳的圓柱清單 SHALL 相等

#### Scenario: 自動擺放結果不變
- **WHEN** 對同一份手術導板檔，分別在本次變更前後執行 Surgical Guide 自動擺放
- **THEN** 兩次的擺放結果 SHALL 相等

### Requirement: 大模型導板孔偵測時間

5M 面 binary STL 的 `drill_cylinders_for_keepout()` 執行時間 SHALL 比本次變更前短，並在 `measurements.md` 記錄同一台機器上的前後量測。

#### Scenario: 5M 面量測
- **WHEN** 以同一份 5M 面 binary STL，在同一台機器上分別量測本次變更前後的 `drill_cylinders_for_keepout()`
- **THEN** 變更後的時間 SHALL 短於變更前，並記錄各段（焊接、邊對照表、BFS、逐 patch 篩選）的時間

