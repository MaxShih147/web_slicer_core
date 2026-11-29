## Context

`POST /api/v2/confirm-model-type`（`agent/api_v2.py` 的 `confirm_model_type_endpoint`）目前的流程：

1. `await file.read()` 讀入整份上傳內容，寫到暫存檔。
2. **在 async 函式裡同步呼叫** `load_trimesh(tmp_path)`（`agent/sla_operations.py`，`trimesh.load` 預設 `process=True`）。
3. `await asyncio.to_thread(confirm_dental_model_type, mesh, target)`。

`confirm_dental_model_type`（`agent/model_classifier.py`）先呼叫 `extract_model_features(mesh, skip_projection_shape=(target == INTRAORAL_SCAN))`，依序計算 PCA、（ProjectionShape）、OpenBoundary、FlatPlane，再依 P0 → P_base → P2 → P3 → P5 決定結果。

DS-Online 在四種牙科模式（Generic 除外）一律以 `target_type=intraoral_scan` 呼叫此端點；多模型時逐一呼叫。

優化前基準（2026-11-25，5M 合成檔 `TriangleStress_5M.stl`，詳見 `6_Handoff/baseline-2026-11-25/README.md`）：

| 項目 | 秒數 |
|---|---|
| 端點經 HTTP 合計 | 16.0–16.6 |
| `load_trimesh` | 7.59–9.89 |
| `confirm_dental_model_type` 合計 | 8.40–11.40 |
| └ `large_outer_flat_plane_stats`（其中 `np.unique(axis=0)` 5.25–7.26） | 6.30–8.59 |
| └ `open_boundary_stats`（`edges_unique`） | 1.65–2.32 |
| 確認期間其他 GET 最長延遲 | 6.98（平常 0.003） |

`agent/stl_io.py` 已有 `read_binary_stl_triangles`、`merge_triangle_vertices`（`agent-large-model-perf` F1-3 為壓印新增），`agent/tests/test_boolean_numpy_io.py` 已驗證其 `vertices`／`faces` 與 `trimesh.load(process=True)` 逐元素相同（含 NaN、重複、退化面與順序）。

## Goals / Non-Goals

**Goals:**

- 5M 口掃檢查由約 16.6 秒降到約 5 秒以內（封閉模型）。
- 確認期間 agent 其他請求不再被卡住（最長延遲 < 1 秒）。
- `data.confirmed`、錯誤碼、`classify-model` 的回應完全不變。

**Non-Goals:**

- B1：`large_outer_flat_plane_stats` 改整數鍵分組（會改變分組語意，需真實檔案驗證，另開 change）。
- 加速有開放邊緣模型（真正的口掃檔）的判斷路徑：這類模型仍走完整流程，只受益於 A。
- 前端快取、匯入時背景判斷、hash 傳檔（C／D／E）。
- Surgical Guide 導板孔避讓的效能。

## Decisions

### D1. 讀檔：`load_trimesh` 內 binary 走 numpy，其餘照舊 `trimesh.load`

在 `agent/stl_io.py` 新增 `load_binary_stl_mesh(path)`，由共用的 `sla_operations.load_trimesh` 先呼叫；回傳 None 時，`load_trimesh` 照舊呼叫 `trimesh.load`：

1. 讀出 binary STL 的全部紀錄（角點＋檔案內法向量）；檔案不是嚴格的 binary STL（ASCII、長度不符、面數 0）時回傳 None。
2. `vertices, faces = merge_triangle_vertices(tris)`。
3. 回傳 `trimesh.Trimesh(vertices=vertices, faces=faces, face_normals=<檔案內法向量，套用與合併相同的有限值遮罩>, process=False)`。

**為什麼要傳入檔案內的法向量**（實作時修正）：原本以為 `trimesh.load` 一律由頂點重算法向量，實作時的測試推翻了這個假設。trimesh 的 STL 載入器會把檔案內的法向量交給 `Trimesh`，`Trimesh` 再判斷：方向與繞序一致就採用檔案值（float32 精度），不一致才重算。`TriangleStress_1M.stl` 的檔案法向量與繞序不一致，所以看起來像「一律重算」；`write_binary_stl` 寫出的檔案則會被採用，與重算值有約 1e-8 的差。把檔案法向量交給 `Trimesh` 後，trimesh 套用同一套規則，封閉、開放、含 NaN／重複／退化面、法向量錯誤的檔案與 1M、5M 實檔的 `face_normals` 全部逐元素相同。

**實測時間（5M）**：讀檔 0.05 秒、頂點合併 3.48 秒、建 `Trimesh` 0.04 秒、首次取 `face_normals`（驗證檔案法向量）0.86 秒，合計約 4.4–5.6 秒，`load_trimesh` 為 7.3–9.9 秒。比原先預估的約 3 秒慢，主要成本是頂點合併。

**為什麼放在 `load_trimesh` 內，不另開讀檔函式**（實作後調整）：初版另外做了 `load_stl_mesh`，只給 `confirm-model-type` 用。讀到的 mesh 已證明與 `trimesh.load` 逐元素相同，所以改放進共用的 `load_trimesh`，讓 `classify-model`、`auto-orient`、`ortho-process`、`generate-hex-grid` 也一起變快，並只留一個讀檔入口。技術不變，只換位置。13 個真實牙科檔與 1M、5M 合成檔的 mesh 都和 `trimesh.load` 相同（measurements.md 第 6 節）。

**不採用 `trimesh.load(process=False)` 再合併**：這樣 ASCII STL 也能用新合併，但讀檔方式改變，要重新驗證，列為後續 change。也不加入 `process(validate=True)` 的退化面、重複面、法向量修正：舊版沒做，加了會改變 mesh。

**替代方案**：直接用 `np.frombuffer(content)` 解析，省掉暫存檔寫入（258 MB 約 0.3 秒）。暫不採用：`read_binary_stl_triangles` 只吃路徑，改介面會擴大範圍；暫存檔另有既有的清理流程。量測後若寫檔佔比明顯再評估。

### D2. 讀檔與判斷整段移到背景執行緒

把「讀檔 → 檢查面數 → `confirm_dental_model_type`」包成一個同步函式，用一次 `await asyncio.to_thread(...)` 執行。例外對應維持現狀：讀檔或面數為 0 → `invalid_model`（422）；判斷失敗 → `internal_error`（500）。在同步函式內以兩種不同的內部例外（或回傳標記）區分「讀檔失敗」與「判斷失敗」，讓端點照舊對應錯誤碼。

**為什麼不只包讀檔**：判斷本來就在 `to_thread`；合成一次呼叫可少一次執行緒切換，錯誤對應也集中。兩者效果相同，選結構較簡單者。

### D3. B2：在 `extract_model_features` 內提早停止，在 `confirm_dental_model_type` 內判斷

1. `extract_model_features` 新增關鍵字參數（暫名 `stop_if_closed: bool = False`）。為 True 時**先**計算 OpenBoundary；若 `open_edge_count == 0`，填好 OpenBoundary 欄位後直接回傳，不計算 PCA、ProjectionShape、FlatPlane。OpenBoundary 計算失敗時照舊記錄錯誤並繼續原流程。
2. `confirm_dental_model_type` 在 `target == INTRAORAL_SCAN` 時傳入 `stop_if_closed=True`；取得 features 後，若 `features.open_edge_count == 0` 直接回傳 `False`，否則照原 P0 → P5 流程。
3. `classify_dental_model()` 與其他 target 不傳此參數，行為不變。

**正確性**：`intraoral_scan` 只在 P3 成立。P3 需要 `large_open_boundary_score >= STRONG_SIGNAL_MIN (0.65)`，該分數是 `min(_soft_greater_than(largest_loop_length_mm, 30, 10), ...)`。開放邊緣為 0 時 `largest_loop_length_mm = 0.0`，`_soft_greater_than(0, 30, 10) = max(0, (0 − 30 + 10) / 20) = 0`，所以分數為 0，P3 不成立；P0（PCA 失敗）對 `intraoral_scan` 也回傳 False。結論：開放邊緣為 0 ⇒ 回傳 False，與完整流程相同。

**為什麼放在 `extract_model_features` 內**：既有 `test_dental_model_type_confirm.py` 以 monkeypatch 取代 `extract_model_features` 餵入模板特徵。把「停止計算」放在被取代的函式內、把「回傳 False」放在讀 `features.open_edge_count` 的地方，既有測試不會因為測試 mesh 本身封閉而被提早回傳干擾（模板的 `intraoral_scan` 情境有開放邊緣）。

**OpenBoundary 先算的順序影響**：只在 `stop_if_closed=True` 時改變計算順序；各組特徵彼此獨立（docstring 已說明各組互不影響），結果相同。有開放邊緣時，後續若再次需要 `edges_unique`，trimesh 會用快取。

**替代方案**：把門檻放寬到「最大開放邊界環長 < 33 mm 就回 False」（由同一公式推得 P3 需要 ≥ 33 mm）。能涵蓋有小破洞的模型，但需要先算完邊界環（Python 迴圈，開放邊緣多時較慢），且推導依賴兩個常數。先採用最簡單、最容易證明的「開放邊緣為 0」，放寬列為 Open Question。

## Risks / Trade-offs

- [numpy 讀法與 trimesh 的 mesh 不完全相同（例如 trimesh 版本更新改了合併規則）] → spec 要求 `vertices`／`faces`／`face_normals` 逐元素相等；以現有 `test_boolean_numpy_io.py` 的極端情境＋ 5M／1M 實檔比對；`merge_triangle_vertices` 已讀 `trimesh.tol.merge` 決定精度。
- [B2 的推導依賴 `LARGE_OPEN_LOOP_*` 與 `STRONG_SIGNAL_MIN` 常數] → 加一個測試：以「開放邊緣為 0」的 features 呼叫 `_compute_signals` 與 `_get_drill_detection_plan`，斷言不會得到「大型開放邊界」；常數日後被調整時該測試會失敗提醒。
- [真實口掃檔與牙科模型未在本機] → B2 只影響封閉模型且可證明等價；A 以逐元素比對驗證。仍向交接人索取真實檔案，做一次 `confirmed` 前後比對作為額外確認（不可使用 `DS-Online/test-models/` 病患資料）。
- [背景執行緒同時處理多個 5M 請求時記憶體尖峰] → 與現況相同（現況判斷也在執行緒內）；不新增併發。
- [效能預估未包含暫存檔寫入與 multipart 解析] → 修改後以同一套腳本（`bench_support.py --confirm`、`block_probe.py`、`time_confirm.py`）重量，數字填入前後比較頁。

## Migration Plan

- 純 agent 內部改動，隨 agent 元件更新發布；無資料遷移。
- 回滾：還原 `api_v2.py`、`model_classifier.py`（與新增的讀檔函式）即可，無狀態殘留。

## Open Questions

以下 2 題不在本 change 處理，移到後續 change（2026-11-29 決定）。

- 是否把 B2 放寬為「最大開放邊界環長 < 33 mm」以涵蓋有小破洞的模型？需要真實檔案評估收益。13 個真實檔中，有破洞的都是口掃與 U 型（開放邊緣 1,000 以上），沒有「小破洞」案例。
- 是否把 `stop_if_closed` 也用於 `classify-model`？`classify` 需要回傳完整類型，封閉模型仍可能是其他類型，不能套用同一個提早回傳。
