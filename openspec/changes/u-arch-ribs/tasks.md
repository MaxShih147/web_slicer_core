## 1. 調查

- [x] 1.1 找出 U 型加底座不開底的原因：`_is_u_arch_from_low_sections()` 直接回傳原模型；挖空後 18 mm 寬度檢查也會擋下
- [x] 1.2 實測 prusa、kuroshio 在封閉距離 2 與 0 時的中空塊數與體積（design D1）
- [x] 1.3 量 U 型底座寬度（7–16 mm）與挖空後空間寬度

## 2. 測試（先寫）

- [x] 2.1 斜牆角度 60° ± 4°、相鄰方向相反
- [x] 2.2 斜牆在空間內、不交叉
- [x] 2.3 空隙 = min（斜牆長度, `hex_cell_radius`）
- [x] 2.4 結果為一整塊、空腔被斜牆分格、開底
- [x] 2.5 每道斜牆底部有排液孔、中段實心
- [x] 2.6 側壁排液孔數量在 1–12
- [x] 2.7 空間太窄時不產生切削
- [x] 2.8 管線：U 型以封閉距離 0 挖空並產生斜牆
- [x] 2.9 管線：挖空失敗、斜牆失敗時回傳原模型
- [x] 2.10 既有 `test_ortho_clean_mesh_reuse.py` 的 U 型流程測試改為新行為

## 3. 實作

- [x] 3.1 新增 `agent/u_arch_ribs.py`（中心線、斜牆配置、牆底與側壁排液孔、切削體）
- [x] 3.2 `agent/ortho_pipeline.py`：U 型分支改呼叫 `_run_u_arch_rib_path()`

## 4. 驗收（自動）

- [x] 4.1 `pytest agent/tests` 全過（既有失敗 `test_prz_print_time.py::test_6_11_single_normal_layer_full_params` 除外）
- [x] 4.2 5 個 U 型加底座檔（照一鍵處理先擺正）：全部完成，每檔 12–14 道斜牆、11–12 個側壁排液孔，1.7–2.6 秒（measurements.md）
- [x] 4.3 6 個實心底座檔：`ortho_result.stl` 與變更前逐位元相同
- [x] 4.4 6 個沒有底座的 U 型口掃檔：在 devstack 後端的 Python 環境（trimesh 4.11）仍完成、回傳原模型
- [x] 4.5 kuroshio 挖空引擎：5 個 U 型加底座檔全部完成

## 5. 驗收（人工）

- [ ] 5.1 使用者確認斜牆、排液孔的外觀與位置
- [ ] 5.2 實際列印：強度、排液、清洗
- [ ] 5.3 前端一鍵處理實際操作（devstack 或測試環境）
