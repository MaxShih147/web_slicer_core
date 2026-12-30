<!-- AUTO-GENERATED (partial): the "Error Code Reference" table below is produced by
`python -m agent.tools.error_codes --write` from `agent/error_codes.py` — do not hand-edit
that table. Everything else in this file (Error Response Format, Endpoints) is
hand-maintained prose and is left untouched by --write. -->

## Error Response Format

```json
{
    "success": false,
    "code": "INTERNAL_ERROR",
    "message": "<thrown exception>",
    "data": {
        "retryable": true,
        "traceId": "<12-char hex>"
    }
}
```

---

## Error Code Reference

| Code | HTTP Status | retryable | 說明 |
|---|---|---|---|
| `INTERNAL_ERROR` | 500 | true | 非預期的伺服器錯誤 |
| `VALIDATION_ERROR` | 400 | false | 請求參數格式或值域錯誤（型別錯誤、非法 enum 值、content-type 不符等） |
| `MISSING_BODY` | 400 | false | 必要欄位或檔案缺失 |
| `CONFIG_VALIDATION_ERROR` | 422 | false | 切片／支撐設定欄位未通過驗證（如 pad_wall_slope 超出 45–90 度範圍、非法列舉值），訊息含欄位名 |
| `JOB_NOT_FOUND` | 404 | false | 指定的 job_id 不存在 |
| `JOB_ALREADY_EXECUTED` | 409 | false | Job 已執行，不再接受修改 |
| `JOB_STILL_PROCESSING` | 200 | true | Job 尚未完成，無法下載結果 |
| `JOB_FAILED` | 409 | false | Job 執行失敗，無法下載結果 |
| `JOB_TIMEOUT` | 409 | false | Job 或計算超過時間上限，已被背景服務強制結束（上限表在 agent/sla_operations.py：產生支撐 300 秒、抽殼 120 秒、切片連續 120 秒沒有輸出或總共 1800 秒、壓字與底座 150 秒、導板轉正 240 秒等） |
| `JOB_CANCELLED` | 409 | true | Job 在完成前被取消：使用者按了取消、頁面已離開，或排隊時已經沒有頁面在查詢它 |
| `JOB_INTERRUPTED` | 409 | true | 背景服務重新啟動時，這個 Job 還在等待或處理中；它不會再執行，請重新送出 |
| `MODEL_NOT_FOUND` | 404 | false | Job 上沒有模型，或指定的 source 檔案不存在 |
| `ORIGIN_FORBIDDEN` | 403 | false | 寫入請求的 Origin 不在 CORS 白名單 |
| `INVALID_MODEL` | 422 | false | STL 內容損壞、格式無效、或幾何載入失敗 |
| `FILE_NOT_FOUND` | 404 | false | 輸出檔案不存在（job 完成但檔案遺失） |
| `BOOLEAN_FAILED` | 422 | false | Boolean 幾何計算失敗（non-manifold、self-intersecting 等） |
| `BOOLEAN_INVALID_MESH` | 422 | false | Boolean 運算前偵測到主模型（mesh_a）的網格含幾何錯誤（如 non-manifold），無法處理 |
| `BOOLEAN_TOOL_MESH_INVALID` | 422 | false | Boolean 運算前偵測到第二個模型（mesh_b，例如文字或加強桿）的網格含幾何錯誤，主模型正常 |
| `BOOLEAN_EMPTY_RESULT` | 422 | false | Boolean 運算完成，但結果沒有剩餘任何面 |
| `NO_DRAIN_HOLES` | 422 | false | 在目前幾何中找不到可放置 drain hole 的 wall edge |
| `NO_HEX_GRID_CELLS` | 422 | false | Hex grid 演算法未產生任何 cell，參數可能超出 hollow mesh 範圍 |
| `HOLLOW_GENERATION_FAILED` | 422 | false | 切片引擎無法產生 hollow interior mesh，且原因不是模型太薄或不封閉 |
| `HOLLOW_MODEL_TOO_THIN` | 422 | false | 模型封閉，但在目前壁厚下內部沒有空間可以挖空 |
| `HOLLOW_INVALID_MESH` | 422 | false | 模型不封閉（有破洞），引擎無法挖空 |
| `BASE_BOUNDARY_NOT_FOUND` | 422 | false | 模型沒有開口，找不到底座邊界 |
| `BASE_BOUNDARY_LOST_AFTER_ORIENT` | 422 | false | 模型轉正並合併頂點後，開口太小而消失 |
| `BASE_GENERATION_FAILED` | 422 | false | 底座的平滑或生成失敗，且原因已知（例如邊界是空的、邊界點數不同） |
| `SUPPORT_HEAD_TOO_WIDE` | 422 | false | 支撐 pinhead 直徑對此幾何無效（`Invalid pinhead diameter`） |
| `SUPPORT_HEAD_PENETRATION_INVALID` | 422 | false | 支撐 head penetration 值無效（`Invalid Head penetration`） |
| `SUPPORT_ELEVATION_TOO_LOW` | 422 | false | 物件抬升高度過低，無法產生支撐（`Elevation is too low for object`） |
| `SUPPORT_POINTS_REQUIRED` | 422 | false | 缺少必要支撐點（`Cannot proceed without support points`） |
| `SUPPORT_PAD_GAP_CONFLICT` | 422 | false | 支撐柱底部落於物件與 pad 的間隙（pillar/pad gap 衝突） |
| `MODEL_OUT_OF_BOUNDS` | 422 | false | 沒有物件完全落在成型體積內（`no object is fully inside the print volume`） |
| `SUPPORT_GENERATION_FAILED` | 422 | false | 支撐生成失敗且無法歸因至更具體代碼（fail-closed fallback，原始 stdout/stderr 只留在 job 資料夾） |
| `SUPPORT_POINTS_MODEL_MISMATCH` | 422 | false | 匯入的支撐點與目前模型不符（依指紋比對判定），不可重試，只能對目前模型重新產生支撐點 |
| `SUPPORT_POINT_SAMPLING_FAILED` | 422 | false | 引擎的支撐點取樣演算法失敗，無法在此模型上取樣出支撐島；建議微調模型擺放角度後重試（`SLA support point generator has failed.`） |
| `SHRINKAGE_COMPENSATION_INVALID` | 422 | false | 物件的縮放與收縮補償使轉換矩陣不可逆（零縮放或零收縮補償），支撐點座標無法映射回輸入模型（`the object transform is not invertible`） |
| `SUPPORT_MESH_EXPORT_FAILED` | 500 | true | 支撐已產生，但引擎無法把支撐 mesh 寫成 STL 檔（伺服器端寫檔失敗，可重試，`Failed to export support mesh`） |
| `SUPPORT_PARAM_INVALID` | 422 | false | Max Connector Length（`support_max_bridge_length`）須為不小於 `1e-4`、Base Diameter（`support_base_diameter`）須為不小於 `2e-4` 的有限數值，否則引擎支撐分群會無窮迴圈 |
| `SUPPORT_POINT_PARAM_INVALID` | 422 | false | 手動支撐點的 `base_radius_mm` 不可為 0（含讀入後會變成 0 的極小正數）；負數或省略代表沿用全域 Base Diameter |
| `PAD_CONFIG_INVALID` | 422 | false | Pad brim 過小，無法在目前組態下產生底座（`Pad brim size is too small`） |
| `EXPOSURE_TIME_OUT_OF_RANGE` | 422 | false | 曝光時間超出印表機設定檔的允許範圍（`Exposition/Initial exposition time is out of printer profile bounds`） |
| `MODEL_MESH_UNSLICEABLE` | 422 | false | 模型幾何無法切片（幾何破損或 non-manifold，`can not be sliced`） |
| `UNPRINTABLE_OBJECT` | 422 | false | 模型包含無法列印的層（建議調整支撐設定，`There are unprintable objects`） |
| `PAD_GENERATION_FAILED` | 422 | false | 在目前組態下無法為此模型產生底座 mesh（`No pad can be generated`） |

---

## Endpoints

### `POST /api/v2/slices`

建立新的 slice job（僅建立 ID，不執行）。

錯誤：

- INTERNAL_ERROR

---

### `PUT /api/v2/slices/{job_id}/config`

更新 job 的切片參數（只能在執行前呼叫）。

錯誤：

- JOB_NOT_FOUND
- JOB_ALREADY_EXECUTED // job 已執行，不在 pending 狀態
- MISSING_BODY // 沒有 config
- VALIDATION_ERROR // content-type 不是 JSON、JSON 格式錯誤、或欄位驗證失敗
- INTERNAL_ERROR

---

### `POST /api/v2/slices/{job_id}/models`

以 JSON 格式新增模型（目前僅支援 `stl_data`，`vertices` 尚未實作）。

錯誤：

- JOB_NOT_FOUND
- JOB_ALREADY_EXECUTED // job 已執行，不在 pending 狀態
- MISSING_BODY // 欄位空白
- VALIDATION_ERROR // content-type 不是 JSON、JSON 格式錯誤、或欄位驗證失敗
- INTERNAL_ERROR

---

### `POST /api/v2/slices/{job_id}/upload`

上傳 STL 檔案（推薦的模型新增方式）。

錯誤：

- JOB_NOT_FOUND
- JOB_ALREADY_EXECUTED // job 已執行，不在 pending 狀態
- MISSING_BODY // 欄位空白
- VALIDATION_ERROR // 檔案格式不符
- INVALID_MODEL // STL 內容損壞或格式無效
- INTERNAL_ERROR

---

### `POST /api/v2/models/missing`

問模型存放區缺哪些模型（以內容指紋查）。

錯誤：

- VALIDATION_ERROR // 指紋不是 64 個小寫十六進位字元

---

### `PUT /api/v2/models/{key}`

把模型（兩張表）存進模型存放區。`key` 是檔案內容的 SHA-256。

錯誤：

- VALIDATION_ERROR // 指紋格式不符
- INVALID_MODEL // 內容不是兩張表，或內容與指紋不符

---

### `POST /api/v2/slices/{job_id}/stored-models`

讓工作使用模型存放區的模型，每個模型附上位置矩陣。多個模型依序合成一盤。

錯誤：

- JOB_NOT_FOUND
- VALIDATION_ERROR // 指紋或矩陣格式不符
- MISSING_BODY // 清單是空的
- MODEL_NOT_FOUND // 存放區沒有這個模型（訊息列出缺的指紋），畫面補傳後重送

---

### `POST /api/v2/auto-process`

一鍵處理整串：一個工作、佔一個排隊位置。進度由 `GET /slices/{jobId}` 的 `autoProcess` 回報。

錯誤：

- MISSING_BODY // 清單是空的
- VALIDATION_ERROR
- MODEL_NOT_FOUND // 存放區沒有清單內的模型

每個模型自己的失敗寫在 `autoProcess.items[].code`，不讓整串失敗。

---

### `POST /api/v2/auto-process/{job_id}/items/{index}/placement`

畫面回報第 index 個模型轉正落地後的位置，該模型隨即開始處理。

錯誤：

- JOB_NOT_FOUND
- VALIDATION_ERROR // 這個模型目前不在等位置
- MODEL_NOT_FOUND
- SUPPORT_PARAM_INVALID 等設定檢查錯誤（與 `PUT /config` 相同）

---

### `POST /api/v2/slices/{job_id}/execute`

開始切片（背景執行）。呼叫後用 `GET /api/v2/slices/{job_id}` 輪詢狀態。

切片結果分類依 CLI 的 exit code、stdout 與 stderr 文字標記判定（見 openspec/changes/add-slicing-error-codes）。

**建立／排程階段錯誤：**

- JOB_NOT_FOUND
- JOB_ALREADY_EXECUTED // job 已執行，不在 pending 狀態
- MODEL_NOT_FOUND // 這個 job id 沒有模型
- INVALID_MODEL // 模型 data 無效
- SHRINKAGE_COMPENSATION_INVALID // 收縮補償打開且任一軸為 0%（execute 開始切片前檢查）
- INTERNAL_ERROR

**切片失敗（背景執行，透過 `GET /api/v2/slices/{job_id}` 輪詢時以 HTTP 200 + `success:false` 回傳具體 code）：**

目前 Web API 可達（11 個具體 code + JOB_FAILED fallback）：

- INVALID_MODEL // STL parse 失敗 / 空模型（LoadPrintData 無法載入模型）
- SUPPORT_ELEVATION_TOO_LOW // 物件抬升高度過低（`Elevation is too low for object`，需傳 supports_enable=true）
- SUPPORT_POINTS_REQUIRED // 缺少必要支撐點（`Cannot proceed without support points`；merge-engine-result-classifiers 補上切片路徑）
- EXPOSURE_TIME_OUT_OF_RANGE // 曝光時間超出印表機設定檔範圍
- SUPPORT_HEAD_PENETRATION_INVALID // head penetration 值無效（`Invalid Head penetration`）
- SUPPORT_HEAD_TOO_WIDE // pinhead 直徑無效（`Invalid pinhead diameter`）
- SUPPORT_PAD_GAP_CONFLICT // 支撐柱底與 pad 間隙衝突（`The endings of the support pillars`）
- PAD_CONFIG_INVALID // pad brim 過小（`Pad brim size is too small`）
- SUPPORT_POINT_SAMPLING_FAILED // 支撐點取樣演算法失敗（`SLA support point generator has failed.`；merge-engine-result-classifiers 新增）
- SHRINKAGE_COMPENSATION_INVALID // 收縮補償導致轉換矩陣不可逆（`the object transform is`；merge-engine-result-classifiers 新增）
- MODEL_OUT_OF_BOUNDS // 沒有物件完全落在成型體積內（stdout 路徑，exit 0 特殊情境）
- MODEL_MESH_UNSLICEABLE // 模型幾何無法切片（`can not be sliced`）
- UNPRINTABLE_OBJECT // 模型含無法列印的層（`There are unprintable objects`）
- PAD_GENERATION_FAILED // 無法產生底座 mesh（`No pad can be generated`，需傳 pad_enable=true）
- JOB_FAILED // 其餘無法歸因的切片失敗（fallback）

**訂正（2026-09-18，add-support-param-validation Task 7.6）**：原本這裡另列一段「分類器支援、但 SLAConfig 未暴露必要設定、現階段 Web API 不可達」，內容是 `PAD_CONFIG_INVALID`／`SUPPORT_PAD_GAP_CONFLICT`——那是舊註記，`pad_wall_thickness`／`pad_brim_size`／`pad_around_object` 現在都已經是 `SLAConfig` 的欄位，兩者已可由 Web API 觸發，故移除該段、併入上方可達清單（呼應 `specs/slicing-error-codes/spec.md` 的「Web API 可達性更新」）。

---

### `POST /api/v2/slices/{job_id}/generate-supports`

僅產生支撐 mesh（背景執行），不切片。完成後可透過 `GET /api/jobs/{job_id}/support.stl` 下載。

結果分類完全依 CLI 的 stdout/stderr 文字標記判定，不依賴 exit code（見 openspec/changes/add-support-generation-error-codes）。

**建立/排程階段錯誤：**

- JOB_NOT_FOUND
- MODEL_NOT_FOUND // 這個 job id 沒有模型
- INVALID_MODEL // 模型 data 無效
- INTERNAL_ERROR

**支撐生成失敗（背景執行，透過 `GET /api/v2/slices/{job_id}` 以 HTTP 200 + `success:false` 回傳具體 code）：**

- SUPPORT_HEAD_TOO_WIDE // pinhead 直徑無效
- SUPPORT_HEAD_PENETRATION_INVALID // head penetration 值無效
- SUPPORT_ELEVATION_TOO_LOW // 抬升高度過低
- SUPPORT_POINTS_REQUIRED // 缺少必要支撐點
- SUPPORT_PAD_GAP_CONFLICT // 支撐柱底與 pad 間隙衝突
- PAD_CONFIG_INVALID // pad brim 過小（merge-engine-result-classifiers 補上支撐路徑，訂正見上方 execute 端點註記）
- SUPPORT_POINT_SAMPLING_FAILED // 支撐點取樣演算法失敗（merge-engine-result-classifiers 新增）
- SHRINKAGE_COMPENSATION_INVALID // 收縮補償導致轉換矩陣不可逆（merge-engine-result-classifiers 新增）
- MODEL_OUT_OF_BOUNDS // 沒有物件完全落在成型體積內
- SUPPORT_GENERATION_FAILED // 無法歸因的 fail-closed fallback（原始 stdout/stderr 只留在 job 資料夾）

**中性結果（非錯誤，job 狀態為 `COMPLETED`）：**

- 當 stdout 標記為 `(pad only)` 或 `No support/pad mesh generated` 時，代表模型實質零支撐柱。此時 job 以 `COMPLETED` 完成，`success:true`，並在狀態回應帶出 `supportOutcome: "SUPPORT_NOT_NEEDED"`、`hasSupportMesh: false`，不阻擋後續切片。
- 當 stdout 標記為 `(supports only)` 或 `(includes supports and pad)` 時為正式成功，`hasSupportMesh: true`。

> `supportOutcome` 欄位語意：`SUPPORT_NOT_NEEDED` 為目前唯一的中性值，僅出現在 `COMPLETED` 且無實際支撐柱的情況；屬 `success:true` 路徑，不進錯誤字典。缺此欄位時視為無中性提示（向後相容）。

---

### `POST /api/v2/slices/{job_id}/generate-hollow`

僅產生挖空 mesh（背景執行），不切片。完成後可透過 `GET /api/jobs/{job_id}/hollow.stl` 下載。

錯誤：

- JOB_NOT_FOUND
- MODEL_NOT_FOUND // 這個 job id 沒有模型
- INVALID_MODEL // 模型 data 無效
- INTERNAL_ERROR

---

### `POST /api/v2/slices/{job_id}/cut`

沿 Z 軸切割模型（背景執行）。

錯誤：

- JOB_NOT_FOUND
- MODEL_NOT_FOUND // 這個 job id 沒有模型
- INVALID_MODEL // 模型 data 無效
- MISSING_BODY // 欄位空白
- VALIDATION_ERROR // cut_height 高於模型高度或低於模型底部、keep_mode 不是 both/upper/lower
- INTERNAL_ERROR

---

### `POST /api/v2/slices/{job_id}/extend-bottom`

將 hollow mesh 底部頂點向下延伸（同步執行，直接覆寫 hollow.stl）。

錯誤：

- JOB_NOT_FOUND
- MODEL_NOT_FOUND // hollow mesh 不存在
- INVALID_MODEL // hollow mesh 無效
- MISSING_BODY // 欄位空白
- VALIDATION_ERROR // `bottom_z_threshold` 高於模型高度或低於 0、`extension_distance` 低於 0
- INTERNAL_ERROR

---

### `POST /api/v2/slices/{job_id}/generate-drain-holes`

在 hex grid wall edge 的中點產生排水孔圓柱 mesh（同步執行）。完成後可透過 `GET /api/jobs/{job_id}/drain_holes.stl` 下載。

錯誤：

- JOB_NOT_FOUND
- MODEL_NOT_FOUND // 這個 job id 沒有模型
- INVALID_MODEL // 模型 data 無效
- MISSING_BODY // 欄位空白
- VALIDATION_ERROR // 參數非數字、低於 0 等
- `NO_DRAIN_HOLES` // 在目前幾何中找不到可放置 drain hole 的 wall edge
- INTERNAL_ERROR

---

### `POST /api/v2/slices/{job_id}/generate-hex-grid`

對 hollow mesh 進行 raycast，產生蜂巢格填充 mesh（同步執行）。完成後可透過 `GET /api/jobs/{job_id}/hex_grid.stl` 下載。同時會產生並儲存 `hollow_aligned.stl`。

錯誤：

- JOB_NOT_FOUND
- MODEL_NOT_FOUND // hollow mesh 不存在
- INVALID_MODEL // hollow mesh 無效 或 load_trimesh 失敗
- MISSING_BODY // 欄位空白
- VALIDATION_ERROR // 參數非數字、低於 0 等
- NO_HEX_GRID_CELLS // Hex grid 演算法未產生任何 cell（參數可能超出 hollow mesh 範圍）
- INTERNAL_ERROR

---

### `POST /api/v2/boolean`

對兩個 mesh 執行 Boolean 運算。

錯誤：

- MISSING_BODY // 欄位空白
- VALIDATION_ERROR // mesh_a 或 mesh_b 不是 STL、或 operation 不是 union/difference/intersection
- INVALID_MODEL // STL 內容損壞或格式無效
- BOOLEAN_FAILED // 幾何計算失敗（non-manifold、self-intersecting 等），retryable: false
- INTERNAL_ERROR

---

### `GET /api/v2/slices/{job_id}`

取得 job 狀態。

**可能錯誤**：`JOB_NOT_FOUND`

失敗的 job 以 **HTTP 200 + `success: false`** 回傳，`code` 為具體原因（`JOB_FAILED`、`HOLLOW_GENERATION_FAILED` 等）。

---

### `GET /api/v2/slices/{job_id}/preview.zip`

**可能錯誤**：`JOB_NOT_FOUND`、`JOB_STILL_PROCESSING`、`JOB_FAILED`、`FILE_NOT_FOUND`

---

### `GET /api/v2/slices/{job_id}/layers.zip`

同 `GET /api/jobs/{job_id}/layers.zip`。

**可能錯誤**：`JOB_NOT_FOUND`、`JOB_STILL_PROCESSING`、`JOB_FAILED`、`FILE_NOT_FOUND`

---

### `POST /api/v2/slices/{job_id}/download.prz`

同 `POST /api/jobs/{job_id}/download.prz`。

**可能錯誤**：`JOB_NOT_FOUND`、`JOB_STILL_PROCESSING`、`JOB_FAILED`、`FILE_NOT_FOUND`

---

### `POST /api/v2/slices/{job_id}/ortho-process`

執行完整 ortho 處理 pipeline（背景執行）。包含 hollow → extend → align → hex grid → drain holes → 多次 boolean 共約 10 個步驟。

完成後可透過 `GET /api/jobs/{job_id}/ortho_result.imesh`（兩張表，`capabilities` 含 `ortho_result_indexed_v1`）或 `GET /api/jobs/{job_id}/ortho_result.stl`（由兩張表當場轉出，給舊版畫面）下載。進度可透過 `GET /api/v2/slices/{job_id}` 的 `orthoProgress` 欄位追蹤。

錯誤：

- JOB_NOT_FOUND
- JOB_ALREADY_EXECUTED // job 已執行，不在 pending 狀態
- MODEL_NOT_FOUND // 沒有上傳模型
- 包含 `generate-hollow`、`extend-bottom`、`generate-hex-grid`、`generate-drain-holes`、`boolean` 的所有錯誤

---