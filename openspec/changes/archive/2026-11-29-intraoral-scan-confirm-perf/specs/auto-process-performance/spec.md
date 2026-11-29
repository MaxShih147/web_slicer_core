## ADDED Requirements

### Requirement: STL 讀檔的 numpy 路徑不得改變 mesh

`agent/sla_operations.py` 的 `load_trimesh(path)` 讀取 binary STL 時改走 numpy（讀出全部紀錄 ＋ `merge_triangle_vertices`，再以 `process=False` 建立 `trimesh.Trimesh`），SHALL 產生與 `trimesh.load(path)`（`process=True`）完全相同的 mesh：`vertices`、`faces` 逐元素相同且順序相同，`face_normals` 相同。所有呼叫 `load_trimesh` 的端點都走這條路徑，包括 `confirm-model-type`、`classify-model`、`auto-orient`、`slices/{job_id}/ortho-process`、`slices/{job_id}/generate-hex-grid`。

numpy 讀法無法處理的輸入（ASCII STL、檔案長度不等於 `84 + 面數 × 50`、面數為 0）SHALL 改用 `trimesh.load`，行為與本次變更前相同。

端點的錯誤碼與 HTTP status SHALL 與本次變更前相同：無法解析或沒有三角面的內容回 `INVALID_MODEL`（422），其餘條件維持 `dental-model-type-confirm` 能力「API 輸入驗證」requirement 的對照表。

#### Scenario: binary STL 的 mesh 與 trimesh.load 相同
- **WHEN** 對同一份 binary STL，分別以 `load_trimesh` 與 `trimesh.load` 建立 mesh
- **THEN** 兩者的 `vertices`、`faces`、`face_normals` SHALL 逐元素相等（含順序）

#### Scenario: 含 NaN、重複、退化三角形的 binary STL
- **WHEN** binary STL 含有座標為 NaN 的三角形、完全重複的三角形或三點共線的退化三角形
- **THEN** `load_trimesh` 建立的 mesh SHALL 與 `trimesh.load` 的結果逐元素相等

#### Scenario: ASCII STL 改用 trimesh.load
- **WHEN** 上傳的檔案是 ASCII STL
- **THEN** `load_trimesh` SHALL 以 `trimesh.load` 讀取
- **AND** `data.confirmed` SHALL 與本次變更前相同

#### Scenario: 長度不符的 binary STL 改用 trimesh.load
- **WHEN** binary STL 的檔案長度不等於 `84 + 面數 × 50`
- **THEN** `load_trimesh` SHALL 以 `trimesh.load` 讀取，回應（成功值或錯誤碼）SHALL 與本次變更前相同

#### Scenario: 確認結果不變
- **WHEN** 對同一份 STL 與同一個 `target_type`，分別在本次變更前後呼叫 `POST /api/v2/confirm-model-type`
- **THEN** 兩次的 `data.confirmed` SHALL 相等

#### Scenario: 其他讀 STL 的端點結果不變
- **WHEN** `classify-model`、`auto-orient`、`ortho-process`、`generate-hex-grid` 讀取同一份 binary STL
- **THEN** 讀到的 mesh SHALL 與本次變更前相同，回應 SHALL 與本次變更前相同

### Requirement: confirm-model-type 不得佔住 agent 事件迴圈

`POST /api/v2/confirm-model-type` 的 STL 讀檔與型別判斷 SHALL 在事件迴圈以外的執行緒執行。端點處理期間，agent 的其他 HTTP 請求 SHALL 能照常回應，不需等待讀檔完成。

#### Scenario: 大模型確認期間其他請求照常回應
- **GIVEN** agent 正在處理一個 5M 面（約 258 MB）binary STL 的 `confirm-model-type` 請求
- **WHEN** 同時每 0.1 秒送出一次 `GET /api/v2/slices/{job_id}`
- **THEN** 這些 GET 請求在 confirm 處理期間的最長延遲 SHALL 小於 1 秒

### Requirement: intraoral_scan 目標在沒有開放邊緣時提早回傳不得改變確認結果

`confirm_dental_model_type(mesh, DentalModelType.INTRAORAL_SCAN)` SHALL 先計算 mesh 的開放邊緣（只被一個三角形使用的邊）數量；數量為 0 時 SHALL 直接回傳 `False`，不執行 PCA、FlatPlane 等其餘特徵擷取。

此提早回傳 SHALL 不改變回傳值：`intraoral_scan` 只會在 P3「大型開放邊界」分支被確認，而開放邊緣數為 0 時 `largest_loop_length_mm` 為 0，`large_open_boundary_score` 為 0，低於 `STRONG_SIGNAL_MIN`，P3 不可能成立。既有 `dental-model-type-confirm` 能力「與完整分類的一致性（無例外）」requirement SHALL 繼續成立。

開放邊緣數大於 0 或開放邊緣計算失敗時，SHALL 走本次變更前的完整流程。其餘七種 target 與 `classify_dental_model()` SHALL 不受影響。

#### Scenario: 封閉模型提早回傳 False
- **GIVEN** 一個沒有任何開放邊緣的封閉 mesh
- **WHEN** 呼叫 `confirm_dental_model_type(mesh, DentalModelType.INTRAORAL_SCAN)`
- **THEN** 回傳值 SHALL 為 `False`
- **AND** SHALL 不呼叫 `large_outer_flat_plane_stats` 與 PCA 特徵擷取

#### Scenario: 與完整判斷一致
- **WHEN** 對同一份 STL，分別以「提早回傳」與「完整流程」呼叫 `confirm_dental_model_type(mesh, DentalModelType.INTRAORAL_SCAN)`
- **THEN** 兩次的回傳值 SHALL 相等
- **AND** SHALL 等於 `classify_dental_model(mesh) == DentalModelType.INTRAORAL_SCAN`

#### Scenario: 有開放邊緣時走完整流程
- **GIVEN** 一個有開放邊緣的 mesh（例如口掃檔）
- **WHEN** 呼叫 `confirm_dental_model_type(mesh, DentalModelType.INTRAORAL_SCAN)`
- **THEN** SHALL 執行本次變更前的完整特徵擷取與判斷
- **AND** 回傳值 SHALL 與本次變更前相同

#### Scenario: 其餘 target 不受影響
- **WHEN** 呼叫 `confirm_dental_model_type(mesh, target)`，`target` 為 `intraoral_scan` 以外的任一 `DentalModelType`
- **THEN** SHALL 不執行此提早回傳，行為與本次變更前相同
