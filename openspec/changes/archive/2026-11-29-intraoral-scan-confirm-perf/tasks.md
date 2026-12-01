## 1. 基準與準備

- [x] 1.1 在功能分支跑 `pytest agent/tests/ -q`，記錄改前的通過／失敗數作為基準（1845 passed、1 failed：既有的 `test_prz_print_time.py::test_6_11_single_normal_layer_full_params`）
- [x] 1.2 確認優化前數字已記錄於 `6_Handoff/baseline-2026-11-25/`（端點 16.0–16.6 秒、`load_trimesh` 7.59–9.89 秒、判斷 8.40–11.40 秒、GET 最長延遲 6.98 秒）
- [x] 1.3 向交接人索取真實牙科模型與口掃檔（非 `DS-Online/test-models/` 病患資料）；取不到時在交付說明註明只用合成檔驗證（已取得：`4_Resource/牙科模型檔/各模式基礎測試/`，6 種模式共 13 個檔）

## 2. A：numpy 讀檔（D1）

- [x] 2.1 先寫測試（會失敗）：`load_stl_mesh` 對 binary STL 的 `vertices`、`faces`、`face_normals` 與 `load_trimesh` 逐元素相等；涵蓋 NaN、重複、退化三角形
- [x] 2.2 先寫測試：ASCII STL、長度不符、面數 0 的檔案退回 `load_trimesh`（以 spy 確認有呼叫）
- [x] 2.3 實作 `load_stl_mesh(path)`：`read_binary_stl_triangles` → `merge_triangle_vertices` → `trimesh.Trimesh(process=False)`，其餘退回 `load_trimesh`
- [x] 2.4 以 `TriangleStress_1M.stl`、`TriangleStress_5M.stl` 比對兩種讀法的 mesh 完全相同

## 3. A：移出事件迴圈（D2）

- [x] 3.1 先寫測試：`confirm-model-type` 的讀檔失敗回 `INVALID_MODEL`（422）、面數 0 回 422、判斷例外回 `INTERNAL_ERROR`（500），與改前相同
- [x] 3.2 把「讀檔 → 檢查面數 → `confirm_dental_model_type`」包成同步函式，以一次 `asyncio.to_thread` 執行；端點改用 `load_stl_mesh`
- [x] 3.3 先寫測試：端點處理期間事件迴圈未被佔住（例如以會阻塞的 fake 讀檔函式，確認另一個協程在讀檔期間能執行）
- [x] 3.4 確認既有 `confirm-model-type` 相關測試全數通過

## 4. B2：無開放邊緣提早回傳（D3）

- [x] 4.1 先寫測試：封閉 mesh 呼叫 `confirm_dental_model_type(mesh, INTRAORAL_SCAN)` 回傳 False，且未呼叫 `large_outer_flat_plane_stats` 與 PCA（spy）
- [x] 4.2 先寫測試：開放邊緣為 0 的 features 經 `_compute_signals`／`_get_drill_detection_plan` 不會得到「大型開放邊界」（守住常數推導）
- [x] 4.3 先寫測試：有開放邊緣的 mesh 走完整流程；其餘七種 target 與 `classify_dental_model()` 不傳 `stop_if_closed`
- [x] 4.4 實作 `extract_model_features(..., stop_if_closed=False)`：為 True 時先算 OpenBoundary，`open_edge_count == 0` 即回傳；OpenBoundary 失敗時照舊繼續
- [x] 4.5 `confirm_dental_model_type` 在 `INTRAORAL_SCAN` 時傳入 `stop_if_closed=True`，`features.open_edge_count == 0` 直接回傳 False
- [x] 4.6 確認 `test_dental_model_type_confirm.py`（含 `test_confirm_matches_classify_for_all_targets`、ProjectionShape 相關測試）全數通過

## 5. 驗收與量測

- [x] 5.1 跑完整 `pytest agent/tests/ -q`，與 1.1 基準比較，沒有新增失敗
- [x] 5.2 有真實檔案時：對每個檔案比對改前改後 `confirm-model-type`（`intraoral_scan`）的 `confirmed` 與 `classify-model` 的結果完全相同（13 個真實檔全部相同，見 measurements.md 第 5 節）
- [x] 5.3 用 `6_Handoff/baseline-2026-11-25/` 的同一套腳本重量（`time_confirm.py`、`bench_support.py --confirm`、`block_probe.py`），同一台機器、新舊交替
- [x] 5.4 在 DS-Online 以 Dental Model 模式實際操作 5M 自動支撐（第 1 次與再按一次），以 `scratch_support_timer.js` 計時
- [x] 5.5 把修改後數字填入前後比較頁（`auto-support-before-after.html` 的 `DATA`，發布到同一網址），並寫入本 change 的 `measurements.md`
- [x] 5.6 `openspec validate intraoral-scan-confirm-perf --strict` 通過
- [x] 5.7 在功能分支 commit（不 push、不開 PR），等使用者確認

## 6. numpy 讀檔搬進共用 `load_trimesh`（D1 調整）

- [x] 6.1 先寫測試（會失敗）：`load_trimesh` 讀 binary STL 時不呼叫 `trimesh.load`；mesh 與直接 `trimesh.load` 逐元素相同（封閉、開放、NaN／重複／退化、錯誤法向量）
- [x] 6.2 先寫測試：ASCII、長度不符、面數 0 仍呼叫 `trimesh.load`
- [x] 6.3 `stl_io.load_stl_mesh` 改為 `load_binary_stl_mesh`（不是 binary 時回傳 None），`load_trimesh` 先呼叫它；`confirm-model-type` 端點改回呼叫 `load_trimesh`
- [x] 6.4 端點事件迴圈測試改成只替換 `load_trimesh`
- [x] 6.5 跑完整 pytest，沒有新增失敗
- [x] 6.6 用 13 個真實檔與 1M、5M 合成檔，比對 `load_trimesh` 與 `trimesh.load` 的 mesh 並計時
