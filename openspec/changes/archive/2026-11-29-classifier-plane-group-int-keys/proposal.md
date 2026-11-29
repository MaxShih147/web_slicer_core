## Why

`large_outer_flat_plane_stats()`（`agent/model_classifier.py`）把每個三角形依「量化後的法向量＋平面偏移」分組，目前用 `np.unique(keys_matrix, axis=0)` 對 (M, 4) 的 float 矩陣做多欄排序。5M 面模型上這一步約 5.3–7.3 秒，是分類特徵擷取最大的單項（基準見 `6_Handoff/baseline-2026-11-25/README.md`）。

`intraoral-scan-confirm-perf`（PR MaxShih147/web_slicer_core#4，已合併）讓封閉模型的口掃檢查跳過這一步，但以下情況仍要跑：
- `classify-model`（所有模型）。
- `confirm-model-type` 的 `intraoral_scan` 目標遇到開放模型（真實口掃檔）。
- `confirm-model-type` 的其他七種目標。

## What Changes

- 把分組鍵從 4 欄 float 改成 1 欄 int64：法向量各分量 `rint(n × 100)`、平面偏移 `rint(offset / 0.2)`，打包成一個整數後做 1D `np.unique`。
- 分組結果 SHALL 與目前完全相同：同一組的三角形、組面積、最大組的選擇（含同面積時取最早出現者）都不變。
- 法向量或偏移含 NaN／Inf 時，改走目前的 float 分組，行為不變。
- 不改 API、不改分類門檻、不改回應格式。

## Capabilities

### New Capabilities

（無）

### Modified Capabilities

- `auto-process-performance`：新增一條「FlatPlane 分組改整數鍵不得改變分類結果」requirement。

## Impact

- 程式：`agent/model_classifier.py` 的 `large_outer_flat_plane_stats()`，約第 236–245 行。
- 受影響端點：`POST /api/v2/classify-model`、`POST /api/v2/confirm-model-type`。
- 測試：新增分組等價測試；以 `4_Resource/牙科模型檔/各模式基礎測試/` 的 13 個真實檔比對所有 target 的結果。不得使用 `DS-Online/test-models/` 病患資料。
- 預期效益：5M 面的分組從約 5.3–7.3 秒降到 1 秒以內（實作後量測確認）。
