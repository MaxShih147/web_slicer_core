## Why

底座生成、一鍵處理、產生支撐、壓字與加強桿失敗時，後端常常知道原因，卻回報通用的錯誤碼。使用者只看到「模型有問題」或「請再試一次」，不知道要修什麼。

2026-12-23 以真實後端 API 與兩個引擎（Prusa、Kuroshio）試跑確認：

- 底座生成的 5 種失敗全部回 `INTERNAL_ERROR`。
- 支撐流程有 5 種引擎錯誤碼被改成 `SUPPORT_GENERATION_FAILED`，其中 3 種是使用者會遇到的。
- 5 種支撐參數錯誤在 `PUT config` 就被擋下，但回應沒有 `fields`／`values`。
- 挖空時「模型太薄」與「模型有破洞」是同一個錯誤碼、同一句話。
- 布林運算（模型合併或相減）不分是主模型還是文字、加強桿破損。
- 找不到鑽孔方向、未挖空時，後端直接回報成功，沒有說明。

## What Changes

- **先建測試**：新增一份案例清單，記錄每一項的觸發方式、目前結果、預期結果。測試在未修改的程式上全部通過後，才開始開發。
- 底座生成改回 `INVALID_MODEL`、`BASE_BOUNDARY_NOT_FOUND`、`BASE_BOUNDARY_LOST_AFTER_ORIENT`、`BASE_GENERATION_FAILED`。
- 支撐流程保留引擎的 `INVALID_MODEL`、`MODEL_MESH_UNSLICEABLE`、`PAD_GENERATION_FAILED`、`EXPOSURE_TIME_OUT_OF_RANGE`。
- 匯出支撐點失敗時記錄錯誤碼。目前任何失敗都沒有錯誤碼。
- 切片時寫出有效的 `bed_shape`。目前的格式無效，引擎不檢查成型範圍，超出的部分會被切掉，工作仍算成功。
- 參數錯誤的 422 回應帶 `fields` 與 `values`。
- 挖空新增 `HOLLOW_MODEL_TOO_THIN`、`HOLLOW_INVALID_MESH`；一鍵處理的六角網格與布林失敗改為保留具體錯誤碼，例如 `NO_HEX_GRID_CELLS`、`BOOLEAN_FAILED`。
- 一鍵處理成功但略過步驟時，回報 `ORTHO_HOLLOW_SKIPPED` 或 `AUTO_ORIENT_NO_DRILL_AXIS`。
- 布林運算新增 `BOOLEAN_TOOL_MESH_INVALID`（第二個模型破損）與 `BOOLEAN_EMPTY_RESULT`（結果是空的）。
- `INVALID_MODEL` 附上檔案損毀的原因代號。

不改引擎原始碼。模型在成型範圍內時，不改任何成功時的幾何結果。

## Capabilities

### New Capabilities

- `model-error-case-catalog`：錯誤案例清單與改前／改後驗證規則。
- `base-generation-error-codes`：底座生成的具體錯誤碼。
- `ortho-process-outcomes`：一鍵處理的具體錯誤碼與「成功但略過」的回報。

### Modified Capabilities

- `support-generation-error-codes`：模型無效、模型太薄、底座失敗與曝光時間，不再退回通用碼。匯出支撐點也記錄錯誤碼。
- `slicing-error-codes`：切片時檢查模型是否超出成型範圍。
- `support-param-validation`：422 回應帶欄位與數值。
- `boolean-non-manifold-tolerance`：區分主模型、第二個模型與空結果。

## Impact

- 程式：`agent/error_codes.py`、`errors.py`、`engine_rules.py`、`support_classifier.py`、`api_v2.py`、`boundary_detection.py`、`ortho_pipeline.py`、`sla_operations.py`、`auto_orient_surg_guide.py`。
- 產出文件：`docs/err_code_spec.md`、`docs/error_codes.json`（由 `agent.tools.error_codes --write` 產生）。
- 前端：DS-Online 的 `clarify-model-error-messages` 依賴本變更。
- 引擎：kuroshio 的 `add-missing-engine-error-codes` 可獨立進行。
- 相容性：新前端遇到舊後端仍顯示原本的通用文字。舊前端遇到新錯誤碼會落到預設文字。
