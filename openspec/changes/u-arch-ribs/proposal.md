## Why

牙科模式的一鍵處理遇到「U 型加底座」的牙模（例：`正畸模型/U型口掃檔_有生成基座/`）時，只會自動擺正，不會開底、不做蜂巢。

原因有兩層（2026-12-08 實測 5 個檔）：
1. `run_ortho_pipeline()` 用 `_is_u_arch_from_low_sections()` 判定為 U 型後，直接 `_complete_as_no_hollow()`，完全不挖空。
2. 即使不跳過，用預設 `hollowing_closing_distance` 2 mm 挖空，U 型底座（寬 7–16 mm）會被「先縮 3+2 mm 再脹 2 mm」切成 1–5 塊零散空腔，最窄處只有 4–9 mm，也過不了挖空後 18 mm 的寬度檢查，蜂巢格（直徑 10 mm）放不進去。

prusa 與 kuroshio 都能挖出 U 型底座的中空；問題在封閉距離與後段規則，不在引擎。

## What Changes

- U 型判定成立時，不再直接回傳原模型，改走「斜牆」流程：
  - 以封閉距離 **0** 挖空（壁厚、品質沿用前端送來的參數）。實測 5 個 U 型加底座檔，中空都是一整條連續的 U 形空間（另有體積約 0 的碎片）。
  - 底部延伸、對齊與蜂巢流程相同（中空底部推到列印平台以下，開底）。
  - 中空裡放斜牆取代蜂巢格：從上往下看，斜牆與所在牆面切線夾 60°、往前傾，相鄰兩道方向相反；一道斜牆的終點到下一道的起點，沿牆面留一段空隙，長度等於斜牆長度、最多一個六邊形邊長（`hex_cell_radius`）。等於六邊形的第 1、3 邊是斜牆，第 2 邊由牆面代替。牆厚 `hex_wall_thickness`。
  - 排液比照蜂巢流程：每道斜牆在平台高度打一個水平排液孔（`drain_hole_radius`，長度 3 倍牆厚）；外殼側壁排液孔每格最多一個、總數最多 12 個、間距至少 6 mm，放在格子長邊中間，不會打在斜牆上。
- 無法挖空（例如沒有底座的開放口掃檔，引擎回 `interior mesh is empty`）、放不下任何斜牆，或斜牆幾何失敗時，維持原本行為：回傳清理後的原模型，工作狀態仍為 completed。
- 非 U 型模型的流程與結果完全不變。

## Capabilities

### New Capabilities

- `ortho-u-arch-ribs`：U 型牙模在 ortho 一鍵處理中的挖空與斜牆、排液規則。

### Modified Capabilities

（無。非 U 型路徑不變；`auto-process-performance` 對 U 型判斷與 cleaned mesh 重用的要求繼續成立。）

## Impact

- 程式：`agent/ortho_pipeline.py`（U 型分支改呼叫 `_run_u_arch_rib_path()`）、新增 `agent/u_arch_ribs.py`。
- 依賴：只用既有依賴（numpy、scipy、shapely、Pillow、trimesh、manifold3d）。
- 測試：新增 `agent/tests/test_u_arch_ribs.py`；`agent/tests/test_ortho_clean_mesh_reuse.py` 的 U 型流程測試改為新行為（仍只載入一次 cleaned mesh、無法挖空時回傳原模型）。
- 時間：U 型加底座每個模型約 1.7–2.5 秒（原本約 0.7 秒，不挖空）；沒有底座的 U 型口掃檔多一次失敗的挖空呼叫，約 +0.3 秒。
- API、前端：不變。前端送的 `orthoProcessingConfig` 參數沿用，只有 U 型路徑忽略 `hollowing_closing_distance`。
