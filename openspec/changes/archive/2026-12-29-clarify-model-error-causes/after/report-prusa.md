# 模型功能錯誤對照表：prusa

- 日期：2026-12-29
- 後端 commit：`0db1629`
- 引擎：`slicer-engine.exe`，sha256 `0dad5c3bf56f`
- 「現在」是這次實際執行的結果。「修改前」是清單的紀錄。
- 「模擬」表示替換了其中一個步驟，不是真實觸發。

| 功能 | 發生什麼事 | 類別 | 觸發 | 修改前 | 現在 | 目標 | 狀態 |
|---|---|---|---|---|---|---|---|
| 底座生成 | 模型是空的，或無法載入<br>`base-empty-model` | 要修改 | 真實 | 500 `INTERNAL_ERROR` | 422 `INVALID_MODEL` | 422 `INVALID_MODEL` | 已完成 |
| 底座生成 | 模型是空的，或無法載入<br>`base-detect-empty-model` | 要修改 | 真實 | 500 `INTERNAL_ERROR` | 422 `INVALID_MODEL` | 422 `INVALID_MODEL` | 已完成 |
| 底座生成 | 找不到底座邊界<br>`base-no-boundary` | 要修改 | 真實 | 500 `INTERNAL_ERROR` | 422 `BASE_BOUNDARY_NOT_FOUND` | 422 `BASE_BOUNDARY_NOT_FOUND` | 已完成 |
| 底座生成 | 轉正後開口消失<br>`base-boundary-lost` | 要修改 | 真實 | 500 `INTERNAL_ERROR` | 422 `BASE_BOUNDARY_LOST_AFTER_ORIENT` | 422 `BASE_BOUNDARY_LOST_AFTER_ORIENT` | 已完成 |
| 底座生成 | 其他計算失敗<br>`base-smooth-empty-loop` | 要修改 | 真實 | 500 `INTERNAL_ERROR` | 422 `BASE_GENERATION_FAILED` | 422 `BASE_GENERATION_FAILED` | 已完成 |
| 底座生成 | 其他計算失敗<br>`base-point-count-mismatch` | 要修改 | 真實 | 500 `INTERNAL_ERROR` | 422 `BASE_GENERATION_FAILED` | 422 `BASE_GENERATION_FAILED` | 已完成 |
| 底座生成 | 非預期的程式錯誤<br>`base-unexpected-crash` | 已完善 | 模擬 | 500 `INTERNAL_ERROR` | 500 `INTERNAL_ERROR` | 500 `INTERNAL_ERROR` | 不改 |
| 底座生成 | 只偵測邊界，模型沒有開口<br>`base-detect-closed-box` | 已完善 | 真實 | 200 成功 | 200 成功 | 200 成功 | 不改 |
| 底座生成 | 正常模型<br>`base-ok` | 正常模型 | 真實 | 200 成功 | 200 成功 | 200 成功 | 不改 |
| 一鍵處理 | 挖空失敗，原因無法細分<br>`ortho-hollow-other` | 要修改 | 真實 | 200 `HOLLOW_GENERATION_FAILED` | 200 `HOLLOW_GENERATION_FAILED` | 200 `HOLLOW_GENERATION_FAILED` | 已完成 |
| 一鍵處理 | 模型太薄，沒有空間挖空<br>`ortho-too-thin` | 要修改 | 真實 | 200 `HOLLOW_GENERATION_FAILED` | 200 `HOLLOW_MODEL_TOO_THIN` | 200 `HOLLOW_MODEL_TOO_THIN` | 已完成 |
| 一鍵處理 | 模型有破洞，無法挖空<br>`ortho-open-mesh` | 要修改 | 真實 | 200 `HOLLOW_GENERATION_FAILED` | 200 `HOLLOW_INVALID_MESH` | 200 `HOLLOW_INVALID_MESH` | 已完成 |
| 一鍵處理 | 六角網格沒有格子<br>`ortho-no-hex-cells` | 要修改 | 模擬 | 200 `JOB_FAILED` | 200 成功 orthoOutcome="ORTHO_HOLLOW_SKIPPED" | 200 成功 orthoOutcome="ORTHO_HOLLOW_SKIPPED" | 已完成 |
| 一鍵處理 | 挖空空間太矮，內部放不下格子<br>`ortho-cavity-too-low` | 要修改 | 真實 | 200 成功 | 200 成功 orthoOutcome="ORTHO_HOLLOW_SKIPPED" | 200 成功 orthoOutcome="ORTHO_HOLLOW_SKIPPED" | 已完成 |
| 一鍵處理 | 模型合併或相減失敗<br>`ortho-boolean-empty` | 要修改 | 真實 | 200 `JOB_FAILED` | 200 `BOOLEAN_EMPTY_RESULT` | 200 `BOOLEAN_EMPTY_RESULT` | 已完成 |
| 一鍵處理 | 手術導板找不到鑽孔方向<br>`ortho-no-drill-axis` | 要修改 | 真實 | 200 成功 rotation_rad=[0.0, 0.0, 0.0] | 200 成功 rotation_rad=[0.0, 0.0, 0.0], orientOutcome="AUTO_ORIENT_NO_DRILL_AXIS" | 200 成功 rotation_rad=[0.0, 0.0, 0.0], orientOutcome="AUTO_ORIENT_NO_DRILL_AXIS" | 已完成 |
| 一鍵處理 | 挖空空間太窄<br>`ortho-hollow-skipped` | 要修改 | 真實 | 200 成功 | 200 成功 orthoOutcome="ORTHO_HOLLOW_SKIPPED" | 200 成功 orthoOutcome="ORTHO_HOLLOW_SKIPPED" | 已完成 |
| 一鍵處理 | 正常模型<br>`ortho-ok` | 正常模型 | 真實 | 200 成功 | 200 成功 | 200 成功 | 不改 |
| 產生支撐 | 引擎讀不到模型<br>`support-invalid-model` | 要修改 | 真實 | 200 `SUPPORT_GENERATION_FAILED` | 200 `INVALID_MODEL` | 200 `INVALID_MODEL` | 已完成 |
| 產生支撐 | 模型比一層還薄<br>`support-too-thin` | 要修改 | 真實 | 200 `SUPPORT_GENERATION_FAILED` | 200 `MODEL_MESH_UNSLICEABLE` | 200 `MODEL_MESH_UNSLICEABLE` | 已完成 |
| 產生支撐 | 無法產生支撐底座<br>`support-pad-failed` | 要修改 | 模擬 | 200 `SUPPORT_GENERATION_FAILED` | 200 `PAD_GENERATION_FAILED` | 200 `PAD_GENERATION_FAILED` | 已完成 |
| 產生支撐 | 抬升高度不足<br>`support-elevation-low` | 要修改 | 真實 | 422 `SUPPORT_ELEVATION_TOO_LOW` | 422 `SUPPORT_ELEVATION_TOO_LOW` fields=["support_object_elevation", "support_head_front_diameter", "support_pillar_diameter", "support_head_width", "support_head_penetration"], values={"support_object_elevation": 0.5, "min_support_object_elevation": 2.2} | 422 `SUPPORT_ELEVATION_TOO_LOW` fields=["support_object_elevation", "support_head_front_diameter", "support_pillar_diameter", "support_head_width", "support_head_penetration"], values={"min_support_object_elevation": 2.2, "support_object_elevation": 0.5} | 已完成 |
| 產生支撐 | 底座安全距離小於間隙<br>`support-pad-gap` | 要修改 | 真實 | 422 `SUPPORT_PAD_GAP_CONFLICT` | 422 `SUPPORT_PAD_GAP_CONFLICT` fields=["support_base_safety_distance", "pad_object_gap"], values={"effective_support_base_safety_distance": 1.0, "pad_object_gap": 3.0} | 422 `SUPPORT_PAD_GAP_CONFLICT` fields=["support_base_safety_distance", "pad_object_gap"], values={"effective_support_base_safety_distance": 1.0, "pad_object_gap": 3.0} | 已完成 |
| 產生支撐 | 底墊斜度不合<br>`support-pad-slope` | 要修改 | 真實 | 422 `PAD_CONFIG_INVALID` | 422 `PAD_CONFIG_INVALID` fields=["pad_wall_slope", "pad_wall_thickness", "pad_brim_size"], values={"pad_wall_slope": 50.0, "min_pad_wall_slope": 51.4} | 422 `PAD_CONFIG_INVALID` fields=["pad_wall_slope", "pad_wall_thickness", "pad_brim_size"], values={"min_pad_wall_slope": 51.4, "pad_wall_slope": 50.0} | 已完成 |
| 產生支撐 | 接觸點大於支撐柱<br>`support-head-wide` | 要修改 | 真實 | 422 `SUPPORT_HEAD_TOO_WIDE` | 422 `SUPPORT_HEAD_TOO_WIDE` fields=["support_head_front_diameter", "support_pillar_diameter"] | 422 `SUPPORT_HEAD_TOO_WIDE` fields=["support_head_front_diameter", "support_pillar_diameter"] | 已完成 |
| 產生支撐 | 穿透深度太大<br>`support-head-deep` | 要修改 | 真實 | 422 `SUPPORT_HEAD_PENETRATION_INVALID` | 422 `SUPPORT_HEAD_PENETRATION_INVALID` fields=["support_head_penetration", "support_head_width"] | 422 `SUPPORT_HEAD_PENETRATION_INVALID` fields=["support_head_penetration", "support_head_width"] | 已完成 |
| 產生支撐 | 匯出支撐點失敗<br>`support-points-model-too-thin` | 要修改 | 真實 | 200 `JOB_FAILED` | 200 `MODEL_MESH_UNSLICEABLE` | 200 `MODEL_MESH_UNSLICEABLE` | 已完成 |
| 產生支撐 | 支撐點屬於另一個模型<br>`support-points-other-model` | 已完善 | 真實 | 200 `SUPPORT_POINTS_MODEL_MISMATCH` | 200 `SUPPORT_POINTS_MODEL_MISMATCH` | 200 `SUPPORT_POINTS_MODEL_MISMATCH` | 不改 |
| 產生支撐 | 找不到支撐點位置<br>`support-sampling-failed` | 已完善 | 模擬 | 200 `SUPPORT_POINT_SAMPLING_FAILED` | 200 `SUPPORT_POINT_SAMPLING_FAILED` | 200 `SUPPORT_POINT_SAMPLING_FAILED` | 不改 |
| 產生支撐 | 收縮補償設為零<br>`support-shrinkage-zero` | 已完善 | 真實 | 422 `SHRINKAGE_COMPENSATION_INVALID` | 422 `SHRINKAGE_COMPENSATION_INVALID` fields=["shrinkage_compensation_x"] | 422 `SHRINKAGE_COMPENSATION_INVALID` fields=["shrinkage_compensation_x"] | 不改 |
| 產生支撐 | 模型超出列印範圍<br>`support-out-of-bounds` | 已完善 | 模擬 | 200 `MODEL_OUT_OF_BOUNDS` | 200 `MODEL_OUT_OF_BOUNDS` | 200 `MODEL_OUT_OF_BOUNDS` | 不改 |
| 產生支撐 | 支撐做好了但存檔失敗<br>`support-export-failed` | 已完善 | 模擬 | 200 `SUPPORT_MESH_EXPORT_FAILED` | 200 `SUPPORT_MESH_EXPORT_FAILED` | 200 `SUPPORT_MESH_EXPORT_FAILED` | 不改 |
| 產生支撐 | 連接跨距或底座直徑是 0<br>`support-base-diameter-zero` | 已完善 | 真實 | 422 `SUPPORT_PARAM_INVALID` errors=[{"loc": ["support_base_diameter"], "msg": "Input should be greater than or equal to 0.0002"}] | 422 `SUPPORT_PARAM_INVALID` errors=[{"loc": ["support_base_diameter"], "msg": "Input should be greater than or equal to 0.0002"}] | 422 `SUPPORT_PARAM_INVALID` errors=[{"loc": ["support_base_diameter"], "msg": "Input should be greater than or equal to 0.0002"}] | 不改 |
| 產生支撐 | 手動支撐點的底座直徑是 0<br>`support-point-base-zero` | 已完善 | 真實 | 422 `SUPPORT_POINT_PARAM_INVALID` errors=[{"loc": ["points", 0, "base_radius_mm"], "msg": "must be at least 0.0001"}] | 422 `SUPPORT_POINT_PARAM_INVALID` errors=[{"loc": ["points", 0, "base_radius_mm"], "msg": "must be at least 0.0001"}] | 422 `SUPPORT_POINT_PARAM_INVALID` errors=[{"loc": ["points", 0, "base_radius_mm"], "msg": "must be at least 0.0001"}] | 不改 |
| 產生支撐 | 正常模型<br>`support-ok` | 正常模型 | 真實 | 200 成功 | 200 成功 | 200 成功 | 不改 |
| 壓字與加強桿 | 模型破損<br>`boolean-model-broken` | 要修改 | 真實 | 422 `BOOLEAN_INVALID_MESH` | 422 `BOOLEAN_INVALID_MESH` | 422 `BOOLEAN_INVALID_MESH` | 已完成 |
| 壓字與加強桿 | 文字或加強桿的形狀有誤<br>`boolean-tool-broken` | 要修改 | 真實 | 422 `BOOLEAN_INVALID_MESH` | 422 `BOOLEAN_TOOL_MESH_INVALID` | 422 `BOOLEAN_TOOL_MESH_INVALID` | 已完成 |
| 壓字與加強桿 | 壓印後模型整個消失<br>`boolean-empty-result` | 要修改 | 真實 | 422 `BOOLEAN_FAILED` | 422 `BOOLEAN_EMPTY_RESULT` | 422 `BOOLEAN_EMPTY_RESULT` | 已完成 |
| 壓字與加強桿 | 壓印或合併計算失敗<br>`boolean-other-failure` | 要修改 | 模擬 | 422 `BOOLEAN_FAILED` | 422 `BOOLEAN_FAILED` | 422 `BOOLEAN_FAILED` | 已完成 |
| 壓字與加強桿 | 正常模型<br>`boolean-ok` | 正常模型 | 真實 | 200 成功 | 200 成功 | 200 成功 | 不改 |
| 各功能共用 | 上傳的模型檔案損毀<br>`upload-truncated` | 要修改 | 真實 | 422 `INVALID_MODEL` | 422 `INVALID_MODEL` reason="TRUNCATED" | 422 `INVALID_MODEL` reason="TRUNCATED" | 已完成 |
| 各功能共用 | 上傳的模型檔案損毀<br>`upload-empty` | 要修改 | 真實 | 422 `INVALID_MODEL` | 422 `INVALID_MODEL` reason="EMPTY" | 422 `INVALID_MODEL` reason="EMPTY" | 已完成 |
| 各功能共用 | 上傳的模型檔案損毀<br>`upload-bad-header` | 要修改 | 真實 | 422 `INVALID_MODEL` | 422 `INVALID_MODEL` reason="BAD_HEADER" | 422 `INVALID_MODEL` reason="BAD_HEADER" | 已完成 |
| 各功能共用 | 某項設定超出範圍<br>`config-out-of-range` | 要修改 | 真實 | 422 `CONFIG_VALIDATION_ERROR` | 422 `CONFIG_VALIDATION_ERROR` fields=["pad_wall_slope"] | 422 `CONFIG_VALIDATION_ERROR` fields=["pad_wall_slope"] | 已完成 |
| 各功能共用 | 送出的資料有欄位無效<br>`request-field-invalid` | 要修改 | 真實 | 400 `VALIDATION_ERROR` | 400 `VALIDATION_ERROR` fields=["target_type"] | 400 `VALIDATION_ERROR` fields=["target_type"] | 已完成 |
| 各功能共用 | 處理太久<br>`job-timeout` | 已完善 | 模擬 | 200 `JOB_TIMEOUT` | 200 `JOB_TIMEOUT` | 200 `JOB_TIMEOUT` | 不改 |
| 各功能共用 | 處理途中本機服務重啟<br>`job-interrupted` | 已完善 | 真實 | 200 `JOB_INTERRUPTED` | 200 `JOB_INTERRUPTED` | 200 `JOB_INTERRUPTED` | 不改 |
| 各功能共用 | 找不到這次處理的資料<br>`job-not-found` | 已完善 | 真實 | 404 `JOB_NOT_FOUND` | 404 `JOB_NOT_FOUND` | 404 `JOB_NOT_FOUND` | 不改 |
| 各功能共用 | 重複執行已完成的處理<br>`job-already-executed` | 已完善 | 模擬 | 409 `JOB_ALREADY_EXECUTED` | 409 `JOB_ALREADY_EXECUTED` | 409 `JOB_ALREADY_EXECUTED` | 不改 |
| 各功能共用 | 找不到模型<br>`model-not-found` | 已完善 | 真實 | 404 `MODEL_NOT_FOUND` | 404 `MODEL_NOT_FOUND` | 404 `MODEL_NOT_FOUND` | 不改 |
| 各功能共用 | 從不允許的網址使用<br>`origin-forbidden` | 已完善 | 真實 | 403 `ORIGIN_FORBIDDEN` | 403 `ORIGIN_FORBIDDEN` | 403 `ORIGIN_FORBIDDEN` | 不改 |
| 引擎 | 沒有支撐點<br>`engine-points-required` | 要修改 | 真實 | 200 `SUPPORT_POINTS_REQUIRED` fields=["supports_enable"] | 200 `SUPPORT_POINTS_REQUIRED` fields=["supports_enable"] | 200 `SUPPORT_POINTS_REQUIRED` fields=["supports_enable"] | 已完成 |
| 引擎 | 模型是空的或面積為零<br>`engine-invalid-model` | 要修改 | 真實 | 200 `INVALID_MODEL` | 200 `INVALID_MODEL` | 200 `INVALID_MODEL` | 已完成 |
| 引擎 | 模型比一層還薄<br>`engine-too-thin` | 要修改 | 真實 | 200 `MODEL_MESH_UNSLICEABLE` | 200 `MODEL_MESH_UNSLICEABLE` | 200 `MODEL_MESH_UNSLICEABLE` | 已完成 |
| 引擎 | 曝光時間超出印表機範圍<br>`engine-exposure` | 要修改 | 真實 | 200 `EXPOSURE_TIME_OUT_OF_RANGE` fields=["exposure_time"], values={"min_exposure_time": 0, "max_exposure_time": 100, "exposure_time": 500} | 200 `EXPOSURE_TIME_OUT_OF_RANGE` fields=["exposure_time"], values={"min_exposure_time": 0, "max_exposure_time": 100, "exposure_time": 500} | 200 `EXPOSURE_TIME_OUT_OF_RANGE` fields=["exposure_time"], values={"min_exposure_time": 0, "max_exposure_time": 100, "exposure_time": 500} | 已完成 |
| 引擎 | 模型超出列印範圍<br>`engine-out-of-bounds` | 要修改 | 真實 | 200 成功 | 200 `MODEL_OUT_OF_BOUNDS` | 200 `MODEL_OUT_OF_BOUNDS` | 已完成 |
| 引擎 | 無法產生支撐底座<br>`engine-pad-failed` | 要修改 | 真實 | 200 `PAD_GENERATION_FAILED` | 200 `PAD_GENERATION_FAILED` | 200 `PAD_GENERATION_FAILED` | 已完成 |
| 引擎 | 正常模型<br>`slice-ok` | 正常模型 | 真實 | 200 成功 | 200 成功 | 200 成功 | 不改 |
