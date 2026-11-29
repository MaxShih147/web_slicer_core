## 1. 測試（先寫，先 fail）

- [x] 1.1 新增 `agent/tests/test_flat_plane_int_keys.py`：隨機 mesh、x.xx5 邊界值、正負零、同面積多組，比對整數鍵與 float `np.unique(axis=0)` 的分組一一對應
- [x] 1.2 測試正負零同組；測試含 NaN 法向量時走舊路徑且結果不變
- [x] 1.3 測試 `large_outer_flat_plane_stats()` 新舊回傳值相等（保留舊實作作為測試內的參考函式）

## 2. 實作

- [x] 2.1 在 `large_outer_flat_plane_stats()` 以整數鍵取代 `keys_matrix` 分組（design D1），其餘 bincount、`first_seen` 邏輯不變
- [x] 2.2 加入非有限值與溢位檢查，失敗時走舊的 float 分組（design D3）

## 3. 驗收

- [x] 3.1 `pytest agent/tests` 全過（既有失敗 `test_prz_print_time.py::test_6_11_single_normal_layer_full_params` 除外）
- [x] 3.2 以 13 個真實牙科檔與各模式更多測試的口掃檔（共 20 個，含 5M）比對變更前後 `classify_dental_model` 與八種 target 的 `confirm_dental_model_type` 結果完全相同（不得使用 `DS-Online/test-models/`）
- [x] 3.3 以 5M 合成檔與最大的口掃資料夾檔量測 `large_outer_flat_plane_stats()` 前後時間，記錄到 `measurements.md`
