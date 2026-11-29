## Why

Surgical Guide 模式的「生成支撐」會先做導板孔避讓（`keep_supports_out_of_guide_holes`，`agent/sla_operations.py:578`）。5M 面模型的基準：
- `load_trimesh` 10.4 秒（PR MaxShih147/web_slicer_core#4 已改用 numpy 讀檔，同大小降到約 3.9 秒）。
- `drill_cylinders_for_keepout` 25.5 秒。
- `keepout_from_mesh` 0 秒（沒找到孔）。

PR #4 後，Surgical Guide 一鍵處理仍要 45.69 秒，其中 `generate-supports` 37.57 秒。導板孔偵測是最大的一段。

這段在 `@serialized_engine_job` 佇列裡執行。它執行期間，同一台 agent 的切片、支撐、挖空等其他工作都要排隊等。

## What Changes

- 先量測：把 `drill_cylinders_for_keepout` 的 25.5 秒拆成焊接、邊對照表、BFS 長區、逐 patch 篩選四段，找出真正的大項。
- 把 `_weld_and_build()` 的純 Python 迴圈改成 numpy：
  - 頂點焊接（Step 1）：`np.unique` 量化鍵取代 dict 迴圈。
  - 邊對照表與相鄰表（Step 3）：排序邊配對建 CSR 相鄰表，取代 dict 迴圈。
- 視量測結果評估 BFS 長區（Step 4）的加速方式。
- 所有改動 SHALL 讓 `rep_of_vertex`、相鄰表內容與順序、每個 patch 的三角形清單逐元素相同。偵測到的鑽孔圓柱 SHALL 不變。
- `_weld_and_build()` 與 `_grow_patches()` 也被自動擺放（auto-orient）使用，所以 auto-orient 結果也 SHALL 不變。

## Capabilities

### New Capabilities

- `surgical-guide-keepout-performance`：導板孔避讓偵測的效能要求與等價條件。

### Modified Capabilities

（無。既有 `surgical-guide-bfs-region-growing-performance` 的 patch 成員逐位元相同要求繼續成立。）

## Impact

- 程式：`agent/auto_orient_surg_guide.py` 的 `_weld_and_build()`（第 225–286 行），可能含 `_grow_patches()`（第 289–368 行）。
- 共用者：`drill_cylinders_for_keepout`（導板孔避讓）與 `compute_auto_orientation_surg_guide_detail`（auto-orient）。
- 既有決策：`surgical-guide-vertex-weld-performance-decision` 以 1M 以下模型、auto-orient 路徑量測，決定 `STOP_VERTEX_WELD`，並提到 `STOP_EDGE_MAP`。本 change 針對 5M 的導板孔避讓路徑重新評估，理由見 design D2。
- 測試：`agent/tests/test_guide_hole_keepout.py`、`agent/tests/test_auto_orient_surg_guide_*.py`；13 個真實牙科檔中的 2 個手術導板檔。不得使用 `DS-Online/test-models/` 病患資料。
- API、前端：不變。
