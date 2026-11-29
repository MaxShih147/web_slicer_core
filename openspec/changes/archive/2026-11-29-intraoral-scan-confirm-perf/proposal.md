## Why

Dental Model、Crown & Bridge、Splint、Surgical Guide 四種模式按「生成支撐」或「一鍵處理」前，前端會先呼叫 `POST /api/v2/confirm-model-type`（`target_type=intraoral_scan`），確認模型是不是口掃檔。5M 面（258 MB）的模型光這一步就要約 16.6 秒，佔 Dental 模式自動支撐全程（約 25 秒）的三分之二；Generic 模式不跑這一步，只要 8.6 秒（量測：2026-11-25，web_slicer_core `dev` `090b4d4`，基準資料在 `6_Handoff/baseline-2026-11-25/`）。

這 16.6 秒幾乎都是與判斷結果無關的成本：

1. **讀檔**：端點在 async 函式裡同步呼叫 `load_trimesh`（`trimesh.load`，5M 約 7.6–9.9 秒）。讀檔期間 agent 的事件迴圈被佔住，其他請求最長要等 6.98 秒（平常 0.003 秒）。
2. **判斷**：`confirm_dental_model_type` 為 `intraoral_scan` 目標仍會跑完 PCA、開放邊界、平面等特徵（5M 約 8.4–11.4 秒，其中 `large_outer_flat_plane_stats` 的 `np.unique(axis=0)` 佔 5.3–7.3 秒）。但封閉模型（沒有任何開放邊緣）不可能被判成口掃，這些計算的結果不會改變答案。

## What Changes

- **A. 讀檔改用 numpy，並移出事件迴圈**：共用的 `load_trimesh` 讀 binary STL 時，改用 `agent/stl_io.py` 已有的 binary 讀取 ＋ `merge_triangle_vertices`（F1-3 壓印已採用、已驗證與 `trimesh.load(process=True)` 逐元素相同），建出 `trimesh.Trimesh(process=False)`。ASCII STL 或 numpy 讀取失敗時，照舊用 `trimesh.load`。所有呼叫 `load_trimesh` 的端點都會變快（`classify-model`、`auto-orient`、`ortho-process`、`generate-hex-grid`），讀到的 mesh 不變。`confirm-model-type` 的讀檔另外改在背景執行緒執行（`asyncio.to_thread`），不再佔住事件迴圈。
- **B2. `intraoral_scan` 目標在沒有開放邊緣時提早回傳 False**：`confirm_dental_model_type(mesh, INTRAORAL_SCAN)` 先算開放邊緣數；數量為 0 時直接回傳 `False`，不再計算 PCA、平面與後續訊號。只有 P3「大型開放邊界」分支會讓 `intraoral_scan` 為 True，而沒有開放邊緣時 `large_open_boundary_score` 必為 0，所以結果不變。
- 對外 API、回應格式、錯誤碼都不變。`classify_dental_model()` 的判斷邏輯不變；`classify-model` 端點只有讀檔變快。

不含：

- **B1**（平面分組改整數鍵）：會改變 `-0.0` 與 `0.0` 的分組，需要真實牙科模型與口掃檔比對判斷結果，等取得測試檔後另開 change。
- **C**（前端記住判斷結果）、**D**（匯入時背景先判斷）、**E**（hash 傳檔／模型快取）：屬 DS-Online 或需前後端共同設計。
- Surgical Guide 的導板孔避讓（`keep_supports_out_of_guide_holes`，5M 約 29 秒）：不同的程式路徑，另案處理。

## Capabilities

### New Capabilities

（無）

### Modified Capabilities

- `auto-process-performance`：新增三條 requirement——STL 讀檔的 numpy 路徑不得改變 mesh、讀檔與判斷不得佔住 agent 事件迴圈、`intraoral_scan` 無開放邊緣的提早回傳不得改變確認結果。既有 requirement 不修改。

## Impact

| 受影響項目 | 類型 | 說明 |
|---|---|---|
| `agent/api_v2.py` | 程式 | `confirm_model_type` 端點：讀檔與判斷移到 `asyncio.to_thread` |
| `agent/sla_operations.py` | 程式 | `load_trimesh`：binary STL 走 numpy 讀檔，其餘照舊 `trimesh.load`。影響所有呼叫者（`classify-model`、`auto-orient`、`ortho-process`、`generate-hex-grid`、`confirm-model-type`） |
| `agent/model_classifier.py` | 程式 | `confirm_dental_model_type`：`intraoral_scan` 目標先算開放邊緣，為 0 時提早回傳 |
| `agent/stl_io.py` | 程式 | 新增 `load_binary_stl_mesh`（讀 binary STL 並建 Trimesh，不是 binary 時回傳 None），供 `load_trimesh` 使用；既有函式不改 |
| `agent/tests/` | 測試 | numpy 讀法與 `load_trimesh` 等價（vertices／faces／face_normals）、ASCII 退回、提早回傳與完整判斷一致、事件迴圈不被佔住 |
| 前端 | 無變更 | DS-Online 不需要改 |
| 對外 API | 無變更 | 端點、回應、錯誤碼不變 |
| 相依套件 | 無新增 | 只用既有 numpy／trimesh |
| 效能預估 | — | 5M 口掃檢查約 16.6 秒 → 約 4–5 秒（讀檔約 3 秒＋開放邊緣約 2 秒）；Dental 自動支撐約 25 秒 → 約 13 秒。修改後以同一套腳本重量，填入前後比較頁 |
