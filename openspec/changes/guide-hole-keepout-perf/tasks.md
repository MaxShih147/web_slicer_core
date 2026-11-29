## 1. 量測（design D1）

- [ ] 1.1 新增量測腳本，分段量測 5M 合成檔與 2 個真實手術導板檔的 Step 1、Step 3、Step 4、逐 patch 篩選，以及峰值記憶體；寫入 `measurements.md`
- [ ] 1.2 依量測結果決定要改的段落（佔比不到 10% 不改），把決定寫回 design
- [ ] 1.3 查 `mesh.edge_faces` 與 `mesh.adj` 的所有使用者，列出需要相容的介面

## 2. 測試（先寫，先 fail）

- [ ] 2.1 保留舊的 `_weld_and_build()` 作為測試內的參考實作
- [ ] 2.2 比對 `rep_of_vertex`、`fi` 逐元素相同（含重複頂點、量化邊界值）
- [ ] 2.3 比對相鄰表內容與順序相同（含非流形邊、退化三角形）
- [ ] 2.4 比對 `_grow_patches()` 的 patch 清單相同

## 3. 實作

- [ ] 3.1 頂點焊接改 numpy（design D3）
- [ ] 3.2 邊對照表與相鄰表改 numpy CSR（design D4），並提供 1.3 列出的相容介面
- [ ] 3.3 1.2 決定要改 BFS 時才做：BFS 改讀 CSR（design D5）

## 4. 驗收

- [ ] 4.1 `pytest agent/tests` 全過（既有失敗 `test_prz_print_time.py::test_6_11_single_normal_layer_full_params` 除外）
- [ ] 4.2 2 個真實手術導板檔：`drill_cylinders_for_keepout()` 與 Surgical Guide 自動擺放結果前後相同（不得使用 `DS-Online/test-models/`）
- [ ] 4.3 5M 合成檔前後量測，記錄到 `measurements.md`
