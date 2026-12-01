# 量測：intraoral-scan-confirm-perf

## 條件

- 日期：2026-11-25；同一台機器、同一時段，新舊交替。
- 舊版＝`dev` `090b4d4` 的 `agent/`（`git archive` 匯出）；新版＝本分支 `feature/intraoral-scan-confirm-perf`。
- 兩者用同一個 Python（`web_slicer_core/.venv`：3.13.14、trimesh 5.1.0、numpy 2.5.2）與同一顆引擎（`slicer-engine/`，fork `2dba35d20`，build `20261125T091833Z`）。
- 模型：`TriangleStress_5M.stl`（5,157,984 面、257.9 MB）、`TriangleStress_1M.stl`（972,248 面）；兩者開放邊緣數皆為 0（封閉）。合成檔，非病患資料。
- 支撐參數：`support_defaults.json` 的 `dental_model`＋`support_strength.medium`。
- 腳本與原始輸出：`6_Handoff/baseline-2026-11-25/`（`time_confirm_old.py`／`time_confirm_new.py`、`bench_support.py`、`block_probe.py`、`after_confirm.txt`、`after_http.jsonl`）。

## 1. 口掃檢查 in-process（讀檔＋`confirm_dental_model_type(intraoral_scan)`，秒）

| 模型 | 舊：讀檔 | 舊：判斷 | **舊：合計** | 新：讀檔 | 新：判斷 | **新：合計** |
|---|---|---|---|---|---|---|
| 5M 第 1 次 | 8.06 | 8.50 | **16.56** | 4.17 | 2.02 | **6.19** |
| 5M 第 2 次 | 7.53 | 8.36 | **15.88** | 4.12 | 2.01 | **6.13** |
| 1M 第 1 次 | 1.50 | 1.45 | **2.95** | 1.12 | 0.36 | **1.48** |
| 1M 第 2 次 | 1.55 | 1.44 | **2.99** | 1.13 | 0.36 | **1.49** |

四次結果皆為 `False`，新舊相同。新版的「判斷」只剩開放邊緣計算（B2 提早回傳）。

## 2. 後端完整流程（依前端順序經 HTTP，5M，Dental，秒）

舊（5188）與新（5189）交替各 3 次。

| 步驟 | 舊 | 新 |
|---|---|---|
| `confirm-model-type` | 16.87 / 16.18 / 16.25 | **6.62 / 6.61 / 6.55** |
| 上傳 | 0.81–0.90 | 0.74–0.78 |
| `generate-supports`＋輪詢 | 7.80–8.02 | 7.80–8.00 |
| **合計** | **26.52 / 25.58 / 25.83** | **16.12 / 15.89 / 15.84** |

- `confirmed` 六次皆為 `false`。支撐 STL 大小新舊相同（5,191,684 bytes）。
- Surgical Guide（口掃檢查＋導板孔避讓）新版 1 次：45.69 秒（口掃 6.64、`generate-supports` 37.57）；改前基準 54.9 秒。導板孔避讓不在本 change 範圍。

## 3. 確認期間其他請求的延遲（`block_probe.py`，5M）

| | 舊 | 新 |
|---|---|---|
| 口掃檢查耗時 | 16.45 秒 | 6.79 秒 |
| 期間 GET 次數 | 47 | 63 |
| **最長 GET 延遲** | **7.25 秒** | **0.11 秒** |
| 平常 GET 延遲 | 0.002 秒 | 0.003 秒 |

符合 spec「最長延遲小於 1 秒」。

## 4. 前端實際操作（DS-Online `dev` `71c2c777`，Dental Model，5M，秒）

同一套計時器（`scratch_support_timer.js` 的 fetch／XHR 包裝），時間從點擊起算。舊版數字為 2026-11-25 優化前基準。

| 階段 | 舊：第 1 次 | 新：第 1 次 | 舊：再按一次 | 新：再按一次 |
|---|---|---|---|---|
| 點擊到送出口掃檢查 | 0.5 | 0.5 | 0.6 | 0.5 |
| 口掃檢查 | 16.9 | **6.6** | 16.4 | **6.4** |
| 建 job＋上傳 | 1.1 | 0.7 | 1.1 | 0.7 |
| `generate-supports`＋輪詢 | 6.5 | 6.4 | 6.7 | 6.4 |
| tree＋pillars | 0.1 | 0.1 | < 0.1 | 0.1 |
| **按下到支撐上畫面** | **25.1** | **14.3** | **24.8** | **14.1** |

主執行緒卡頓（匯出 STL）新舊相同：點擊時約 0.5 秒、口掃檢查尾段約 0.5–0.8 秒。

## 5. 真實牙科檔（tasks 1.3、5.2）

- 檔案：`4_Resource/牙科模型檔/各模式基礎測試/` 的 6 種模式、13 個檔（2.9 萬–54.5 萬面）。本文只列模式，不列檔名。
- 方法：舊（`090b4d4`，`load_trimesh`）與新（`load_stl_mesh`）各跑 2 輪、交替執行。比對 `confirm_dental_model_type(intraoral_scan)` 與 `classify_dental_model`。腳本：`real_compare.py`、`real_mesh_eq.py`。
- 網格一致性：13 個檔的 `vertices`、`faces`、`face_normals` 在 `load_trimesh` 與 `load_stl_mesh` 之間完全相同（`np.array_equal`）。

| 模式資料夾 | 面數 | 開放邊緣 | `confirmed` | `classify` | 新舊相同 | 口掃檢查 舊 → 新（讀檔＋判斷，秒，第 2 輪） |
|---|---|---|---|---|---|---|
| CB | 28,720 | 0 | false | crown | 是 | 0.59 → 0.55 |
| CB | 178,494 | 0 | false | bridge | 是 | 0.37 → 0.12 |
| CB | 70,930 | 0 | false | crown | 是 | 0.14 → 0.05 |
| U 型 | 361,184 | 3,626 | false | u_shaped_dental_model | 是 | 0.80 → 0.65 |
| U 型 | 293,095 | 3,505 | false | u_shaped_dental_model | 是 | 0.63 → 0.49 |
| 口掃 | 281,479 | 1,070 | **true** | intraoral_scan | 是 | 0.57 → 0.46 |
| 口掃 | 291,327 | 1,047 | **true** | intraoral_scan | 是 | 0.60 → 0.48 |
| 咬合板 | 545,428 | 0 | false | splint | 是 | 1.33 → 0.44 |
| 咬合板 | 162,370 | 0 | false | splint | 是 | 0.33 → 0.10 |
| 手術導板 | 152,854 | 0 | false | surgical_guide | 是 | 0.31 → 0.09 |
| 手術導板 | 86,228 | 0 | false | surgical_guide | 是 | 0.16 → 0.04 |
| 牙科模型 | 166,672 | 0 | false | dental_model | 是 | 0.31 → 0.10 |
| 牙科模型 | 166,250 | 0 | false | dental_model | 是 | 0.33 → 0.10 |

- 4 輪的 `confirmed` 與 `classify` 全部相同。兩個口掃檔仍確認為 `true`。
- 有開放邊緣的檔（口掃、U 型）不走 B2，只省讀檔時間（約 0.1 秒）。
- 封閉的檔走 B2，判斷從 0.1–0.8 秒降到 0.01–0.15 秒。
- 這些真實檔都小於 60 萬面，口掃檢查原本就在 1.4 秒以內。本 change 的大幅提速只出現在百萬面以上的大型模型。
- CB 第 1 個檔的讀檔約 0.55 秒，新舊相同，是該行程第一次讀檔的固定成本。

## 解讀

- 口掃檢查：5M 約 16.3 → 6.6 秒（−60%），1M 約 3.0 → 1.5 秒（−50%）。
- 讀檔（A）：5M 7.5–8.1 → 4.1–4.2 秒；剩下的主要是頂點合併（約 3.5 秒）。
- 判斷（B2）：封閉模型 8.4–8.5 → 2.0 秒；剩下的是開放邊緣計算（`edges_unique`）。
- Dental 自動支撐 UI 全程約 25 → 14 秒（−43%），Generic 模式為 8.6 秒，差距剩約 5.5 秒（口掃檢查本身）。
- 確認期間 agent 不再卡住其他請求。

## 沒有量到

- 真實檔的 HTTP 與前端 UI 全程：只量了 in-process。端點用的就是同一段讀檔＋判斷。
- 大於百萬面的真實牙科檔：手邊沒有，只用合成檔 `TriangleStress_1M`／`5M` 量。

## 6. numpy 讀檔搬進 `load_trimesh` 後（2026-11-29）

- 改動：`load_trimesh` 內 binary STL 走 numpy，其餘照舊 `trimesh.load`。所有呼叫 `load_trimesh` 的端點都受益：`classify-model`、`auto-orient`、`ortho-process`、`generate-hex-grid`、`confirm-model-type`。
- 方法：同一行程內對每個檔先跑 `trimesh.load`（舊）再跑 `load_trimesh`（新），比對 `vertices`、`faces`、`face_normals`。腳本：`load_eq_time.py`。
- 結果：15 個檔（13 個真實檔＋ 1M、5M 合成檔）的 mesh 全部逐元素相同。

| 檔案 | 面數 | 舊：`trimesh.load`（秒） | 新：`load_trimesh`（秒） |
|---|---|---|---|
| 真實檔（13 個） | 2.9 萬–54.5 萬 | 0.02–0.61 | 0.01–0.30 |
| `TriangleStress_1M` | 972,248 | 1.16 | 0.64 |
| `TriangleStress_5M` | 5,157,984 | 7.76 | 3.94 |

- 讀檔時間約減半。下游計算吃到的 mesh 相同，所以 4 個端點的回應不變；這 4 個端點的全程時間沒有另外量。
- `ortho-process` 與 `generate-hex-grid` 每次讀 2 個檔，大檔上省下的時間是讀 1 次的 2 倍。
