## 1. 實作

- [x] 1.1 前置整理另存 `model_clean.imesh`，pipeline 讀它
- [x] 1.2 三條結果路徑存 `ortho_result.imesh`
- [x] 1.3 `ortho_result.imesh` 入口；`ortho_result.stl` 當場轉檔；`capabilities`
- [x] 1.4 `docs/err_code_spec.md` 同步

## 2. 驗證

- [x] 2.1 `agent/tests/test_ortho_indexed_result.py` 先紅後綠；`test_ortho_clean_mesh_reuse.py`、`test_u_arch_ribs.py` 改成新格式
- [x] 2.2 `pytest agent/tests`：1871 passed，2 failed（`test_nan_duplicate_and_degenerate_faces`、`test_mesh_equals_trimesh_load`，改動前就失敗，numpy 版本不同）
- [x] 2.3 出貨版 Python 與引擎實測：U 型 1M／5M、一般鏤空 5.6M 的頂點數、三角形數、體積與改動前相同；5M 計算 22.2 → 16.2 秒；舊畫面要 STL 成功。不鏤空路徑只有自動測試
- [ ] 2.4 重新打包的 Local Agent 上由人員手動驗收
