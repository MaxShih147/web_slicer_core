## Context

錯誤要經過三段才到使用者：引擎 → 後端分類 → 前端文案。本變更處理第二段。

三個 repo 的分工：

| Repo | Change | 內容 |
|---|---|---|
| web_slicer_core | `clarify-model-error-causes` | 本變更，錯誤碼的權威定義 |
| DS-Online | `clarify-model-error-messages` | 文案、四語、面板 |
| kuroshio | `add-missing-engine-error-codes` | 引擎補上缺少的錯誤碼 |

給 PM 看的完整清單：https://claude.ai/artifact/99NpZWawnQAriDNsbx2uxu

## Goals / Non-Goals

**Goals**

- 後端知道的原因，都以具體錯誤碼送出。
- 每一項都有可重複的觸發方式，並留下改前與改後的證據。
- Prusa 與 Kuroshio 都能通過同一份案例清單。

**Non-Goals**

- 不改引擎原始碼。
- 不改成功時的幾何、角度或檔案內容。
- 不調整 HTTP 路徑與既有欄位。

## Decisions

### D1：一份案例清單，用狀態切換預期結果

清單放在 `agent/tests/data/model_error_cases.json`。每筆包含 `id`、`feature`、`trigger`（`real`／`stub`）、`engines`、`current`、`expected`、`status`。

- `status: baseline`：測試比對 `current`。
- `status: done`：測試比對 `expected`。

開發時先把一筆改成 `done`，確認測試失敗，再改程式。這讓每一項都有「改前失敗、改後通過」的證據。

不採用 `xfail`（標記為預期失敗）：它無法證明目前的錯誤訊息到底是什麼。

### D2：測試模型由程式產生

固定用方塊、球、薄片與刻意破壞的網格。不使用 `test-models/`，因為那是病患資料。

### D3：無法自然觸發的項目用模擬

`NO_HEX_GRID_CELLS`與 `PAD_GENERATION_FAILED` 用 `monkeypatch` 替換內部步驟或 `sla_operations.run_engine_cli`。清單標為 `stub`，報告不得把它寫成真實觸發。「略過挖空」已找到真實案例：60 × 20 × 20 mm 的底座。

### D4：挖空原因由後端判斷

兩個引擎都把破洞模型說成太薄，所以不能只看引擎訊息。引擎挖空失敗後，後端依序判斷：

1. 輸入網格不封閉 → `HOLLOW_INVALID_MESH`。
2. 網格封閉，且引擎回報沒有內部空間 → `HOLLOW_MODEL_TOO_THIN`。
3. 其他 → `HOLLOW_GENERATION_FAILED`。

只在失敗後才檢查，所以成功流程不會變慢，也不會多擋模型。

壁厚小於或等於 0 時，直接歸為 `HOLLOW_GENERATION_FAILED`。2026-12-27 實測：壁厚為 0 時，參考引擎的訊息與「模型太薄」相同，Kuroshio 則說壁厚必須大於 0。只看訊息會讓兩個引擎的結果不同。

### D5：略過步驟不是失敗

沿用 `supportOutcome` 的做法。工作仍是 `COMPLETED`，另外帶 `orthoOutcome` 或 `orientOutcome`。這些值不登記為錯誤碼，因為它們不是錯誤。

### D6：布林運算只說「第二個模型」

後端不知道第二個模型是文字還是加強桿，所以用 `BOOLEAN_TOOL_MESH_INVALID`。前端依功能顯示「文字」或「加強桿」。

### D7：傾斜分離的訊息維持 fallback，不新增錯誤碼

引擎在 `use_tilt` 關閉且 `tower_hop_height` 為 0 時會報錯。`SLAConfig` 沒有這兩個欄位，`generate_config_ini` 不會寫出它們，引擎因此使用預設值（傾斜開啟）。使用者無法觸發這個錯誤。PM 已於 2026-12-24 決定移出範圍。`engine_rules.py` 既有的 `fallback_by_design` 規則保持不變。日後若後端開始傳送這兩個欄位，再重新評估。

### D8：支撐流程回報曝光時間，但不處理無法列印的層

- `EXPOSURE_TIME_OUT_OF_RANGE`：DS-Online 產生支撐時不傳曝光時間，所以畫面上不會發生。PM 於 2026-12-24 把它移出範圍。Kuroshio 驗收又列出這一項，PM 於 2026-12-27 要求處理。修改只是讓既有規則也適用於支撐流程，文案也已存在，所以一併完成。
- `UNPRINTABLE_OBJECT`：支撐流程在底座步驟後就停止，不會執行到這項檢查。維持既有的 fallback。

### D9：底座邊界點數不同，不另設錯誤碼

前端平滑後的點數與原邊界相同，使用者遇不到點數不同的情況。若真的發生，歸為 `BASE_GENERATION_FAILED`。PM 已於 2026-12-24 決定不新增 `BASE_BOUNDARY_MISMATCH`。

### D10：只有切片檢查成型範圍

`bed_shape` 以前寫成 `寬,高`，不是有效外框，所以兩個引擎都不檢查成型範圍。改成四個角的外框後，兩個引擎都會回報 `MODEL_OUT_OF_BOUNDS`。

只在切片時改。DS-Online 產生支撐時不傳印表機尺寸，後端使用預設的 120 × 68 mm。若支撐流程也檢查，大型印表機上超過 120 mm 的模型會被誤擋。2026-12-27 以 130 mm 的方塊實測，兩個引擎都會誤擋。

支撐流程也不能省略這一行：參考引擎會改用自己預設的平台來檢查。因此維持原本的寫法。

## Risks / Trade-offs

- [以前會成功的切片，現在可能失敗] → 只影響超出成型範圍的模型，以前的結果會缺少一部分。本機 130 筆切片紀錄都在範圍內。

- [新錯誤碼先於前端上線] → 舊前端會顯示預設文字。兩個 repo 同一個版本發布。
- [Kuroshio 尚未補碼時，案例結果不同] → 清單的 `current`／`expected` 可依引擎分開記錄。Kuroshio 完成前，未補的案例維持 `baseline`。
- [本機 `kuroshio.exe` 比原始碼舊] → 建基準前先重新編譯，並在報告記錄 commit。
- [`u-arch-ribs` 也改 `ortho_pipeline.py`] → 動工前先確認它已合併，再從最新的 `dev` 開分支。
- [`restore-agent-test-baseline` 未完成，既有測試可能有失敗] → 任務 1.1 先記錄既有失敗，不與本變更混淆。

## Migration Plan

沒有資料轉換。舊的 `status.json` 沒有新欄位，讀取時視為沒有。要退回時，還原程式即可。
