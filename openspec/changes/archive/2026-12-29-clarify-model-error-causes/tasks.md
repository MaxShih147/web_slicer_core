每組完成後才進入下一組。**第 1 組不得修改 `agent/` 的產品程式，只能新增測試與測試資料。**

## 1. 建立測試與現況基準（優先）

- [x] 1.1 從最新 `dev` 開分支 `improve/clarify-model-error-causes`。確認 `u-arch-ribs` 是否已合併。執行 `python -m pytest agent/tests -q`，記錄既有失敗
- [x] 1.2 重新編譯 Kuroshio（`cargo build --release`），記錄兩個引擎的 commit 與路徑
- [x] 1.3 建立測試模型產生器 `agent/tests/model_error_shapes.py`：空 STL、封閉方塊、裂縫方塊、開口方塊、3 mm 方塊、0.01 mm 薄片、零面積三角形、三面共邊的壞網格
- [x] 1.4 建立 `agent/tests/data/model_error_cases.json`，填入本變更的後端項目，狀態全為 `baseline`。涵蓋底座 4 項、一鍵處理 8 項、支撐 8 項、布林運算、共用 3 項與 Kuroshio 9 項
- [x] 1.5 在清單加入已完善的後端項目，防止改壞
- [x] 1.6 建立 `agent/tests/test_model_error_cases.py`，經由 API 執行真實案例，比對錯誤碼、HTTP 狀態、`message` 與 `data`
- [x] 1.7 加入模擬案例，並標記為 `stub`
- [x] 1.8 建立對照表工具 `agent/tools/model_error_report.py`
- [x] 1.9 分別以 Prusa 與 Kuroshio 執行案例測試，全部通過。把一筆改為 `done`，確認它會失敗，再改回來
- [x] 1.10 產生「修改前」對照表，並匯出真實回應給 DS-Online 測試使用

第 1 組於 2026-12-27 完成：

- 既有測試沒有失敗（1990 筆通過）。`u-arch-ribs` 已合併到 `dev`。
- 清單共 57 筆：要修改 37、已完善 15、正常模型 5。其中 48 筆真實觸發，9 筆模擬。
- 兩個引擎都全部通過。Prusa 建置編號 `20261130T100419Z`，Kuroshio commit `1368360`。沒有引擎時略過 20 筆。
- 把 27 筆尚未修改的案例暫時改為 `done`：24 筆失敗。其餘 3 筆的錯誤碼不變，只改前端文字。
- `UNPRINTABLE_OBJECT` 沒有列入：從 DS-Online 無法觸發，Kuroshio 也決定不開發。`SHRINKAGE_COMPENSATION_INVALID` 在後端就會擋下，不會執行到引擎。
- 對照表與真實回應在 `baseline/`。重新產生：`python -m agent.tools.model_error_report --out <資料夾>`。

## 2. 開發前檢查點

- [x] 2.1 請 PM 確認：修改前對照表正確、文案可用（文案 2026-12-24、對照表 2026-12-27 確認）
- [x] 2.2 確認第 1 組全部完成。未完成時不得開始第 3 組

## 3. 登記錯誤碼

- [x] 3.1 在 `agent/error_codes.py` 與 `errors.py` 登記新錯誤碼：3 個 `BASE_*`、`HOLLOW_MODEL_TOO_THIN`、`HOLLOW_INVALID_MESH`、`BOOLEAN_TOOL_MESH_INVALID`、`BOOLEAN_EMPTY_RESULT`
- [x] 3.2 執行 `python -m agent.tools.error_codes --write`，再執行 `--check`

## 4. 逐項開發

每一項都照這個順序：把案例改為 `done` → 確認測試失敗 → 修改程式 → 確認測試通過。

- [x] 4.1 底座生成的 4 項
- [x] 4.2 支撐流程保留 4 個引擎錯誤碼（`INVALID_MODEL`、`MODEL_MESH_UNSLICEABLE`、`PAD_GENERATION_FAILED`、`EXPOSURE_TIME_OUT_OF_RANGE`），並更新 `test_support_classifier.py` 中的舊預期
- [x] 4.3 參數錯誤的 422 回應帶 `fields` 與 `values`。`CONFIG_VALIDATION_ERROR` 與 `VALIDATION_ERROR` 帶 `fields`
- [x] 4.4 布林運算區分主模型、第二個模型與空結果
- [x] 4.5 挖空區分太薄與破洞
- [x] 4.6 一鍵處理保留布林錯誤碼
- [x] 4.7 回報 `orthoOutcome` 與 `orientOutcome`
- [x] 4.8 `INVALID_MODEL` 附 `data.reason`
- [x] 4.9 匯出支撐點失敗時記錄錯誤碼
- [x] 4.11 挖空空間內沒有格子時，保留原模型並回報 `ORTHO_HOLLOW_SKIPPED`，不再回報 `NO_HEX_GRID_CELLS`（PM 於 2026-12-29 決定）。獨立端點 `generate-hex-grid` 不變
- [x] 4.10 切片時寫出有效的 `bed_shape`，支撐流程不檢查（design D10）

4.2、4.9、4.10 來自 Kuroshio 的驗收紀錄，PM 於 2026-12-27 要求先處理，所以早於第 1 組完成。改前失敗、改後通過的測試在 `agent/tests/test_engine_reasons_reach_the_job.py`。第 1 組建立案例清單時，這些項目直接記為 `done`。

## 5. 驗收

- [x] 5.1 確認 kuroshio 的 `add-missing-engine-error-codes` 進度：哪些錯誤碼已完成並合併。尚未開始時提醒 PM。已完成時重新編譯 Kuroshio，再進入 5.2
- [x] 5.2 分別以兩個引擎執行案例測試。Kuroshio 尚未補碼的項目維持 `baseline`，並在報告列出
- [x] 5.3 執行 `python -m pytest agent/tests -q`，與 1.1 相比沒有新的失敗
- [x] 5.4 產生「修改後」對照表（`after/`，已產生），交給 PM 確認。PM 於 2026-12-29 確認完成
- [x] 5.5 通知 DS-Online 同步 `docs/error_codes.json` 與新的真實回應
