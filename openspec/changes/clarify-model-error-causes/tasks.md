每組完成後才進入下一組。**第 1 組不得修改 `agent/` 的產品程式，只能新增測試與測試資料。**

## 1. 建立測試與現況基準（優先）

- [ ] 1.1 從最新 `dev` 開分支 `improve/clarify-model-error-causes`。確認 `u-arch-ribs` 是否已合併。執行 `python -m pytest agent/tests -q`，記錄既有失敗
- [ ] 1.2 重新編譯 Kuroshio（`cargo build --release`），記錄兩個引擎的 commit 與路徑
- [ ] 1.3 建立測試模型產生器 `agent/tests/model_error_shapes.py`：空 STL、封閉方塊、裂縫方塊、開口方塊、3 mm 方塊、0.01 mm 薄片、零面積三角形、三面共邊的壞網格
- [ ] 1.4 建立 `agent/tests/data/model_error_cases.json`，填入本變更的後端項目，狀態全為 `baseline`。涵蓋底座 4 項、一鍵處理 8 項、支撐 8 項、布林運算、共用 3 項與 Kuroshio 9 項
- [ ] 1.5 在清單加入已完善的後端項目，防止改壞
- [ ] 1.6 建立 `agent/tests/test_model_error_cases.py`，經由 API 執行真實案例，比對錯誤碼、HTTP 狀態、`message` 與 `data`
- [ ] 1.7 加入模擬案例，並標記為 `stub`
- [ ] 1.8 建立對照表工具 `agent/tools/model_error_report.py`
- [ ] 1.9 分別以 Prusa 與 Kuroshio 執行案例測試，全部通過。把一筆改為 `done`，確認它會失敗，再改回來
- [ ] 1.10 產生「修改前」對照表，並匯出真實回應給 DS-Online 測試使用

## 2. 開發前檢查點

- [ ] 2.1 請 PM 確認：修改前對照表正確、文案可用
- [ ] 2.2 確認第 1 組全部完成。未完成時不得開始第 3 組

## 3. 登記錯誤碼

- [ ] 3.1 在 `agent/error_codes.py` 與 `errors.py` 登記新錯誤碼：3 個 `BASE_*`、`HOLLOW_MODEL_TOO_THIN`、`HOLLOW_INVALID_MESH`、`BOOLEAN_TOOL_MESH_INVALID`、`BOOLEAN_EMPTY_RESULT`
- [ ] 3.2 執行 `python -m agent.tools.error_codes --write`，再執行 `--check`

## 4. 逐項開發

每一項都照這個順序：把案例改為 `done` → 確認測試失敗 → 修改程式 → 確認測試通過。

- [ ] 4.1 底座生成的 4 項
- [x] 4.2 支撐流程保留 4 個引擎錯誤碼（`INVALID_MODEL`、`MODEL_MESH_UNSLICEABLE`、`PAD_GENERATION_FAILED`、`EXPOSURE_TIME_OUT_OF_RANGE`），並更新 `test_support_classifier.py` 中的舊預期
- [ ] 4.3 參數錯誤的 422 回應帶 `fields` 與 `values`
- [ ] 4.4 布林運算區分主模型、第二個模型與空結果
- [ ] 4.5 挖空區分太薄與破洞
- [ ] 4.6 一鍵處理保留 `NO_HEX_GRID_CELLS` 與布林錯誤碼
- [ ] 4.7 回報 `orthoOutcome` 與 `orientOutcome`
- [ ] 4.8 `INVALID_MODEL` 附 `data.reason`
- [x] 4.9 匯出支撐點失敗時記錄錯誤碼
- [x] 4.10 切片時寫出有效的 `bed_shape`，支撐流程不檢查（design D10）

4.2、4.9、4.10 來自 Kuroshio 的驗收紀錄，PM 於 2026-12-27 要求先處理，所以早於第 1 組完成。改前失敗、改後通過的測試在 `agent/tests/test_engine_reasons_reach_the_job.py`。第 1 組建立案例清單時，這些項目直接記為 `done`。

## 5. 驗收

- [ ] 5.1 確認 kuroshio 的 `add-missing-engine-error-codes` 進度：哪些錯誤碼已完成並合併。尚未開始時提醒 PM。已完成時重新編譯 Kuroshio，再進入 5.2
- [ ] 5.2 分別以兩個引擎執行案例測試。Kuroshio 尚未補碼的項目維持 `baseline`，並在報告列出
- [ ] 5.3 執行 `python -m pytest agent/tests -q`，與 1.1 相比沒有新的失敗
- [ ] 5.4 產生「修改後」對照表，交給 PM 確認
- [ ] 5.5 通知 DS-Online 同步 `docs/error_codes.json` 與新的真實回應
