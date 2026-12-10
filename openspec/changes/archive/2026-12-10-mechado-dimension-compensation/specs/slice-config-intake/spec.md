# Spec Delta

## ADDED Requirements

### Requirement: 從 mechado 萃取收縮補償並自動打開開關

切片 job 的 mechado config 中，`Print` 區段含 `Shrinkage Compensation X`、`Y`、`Z` 任一鍵且值不是 `null` 時，系統 SHALL 打開收縮補償（`shrinkage_compensation = 1`），並把收到的值照原樣寫進對應的 `shrinkage_compensation_x/y/z`。值的單位是百分比，系統 MUST NOT 再做任何換算。沒收到的軸 SHALL 使用預設值 100。

#### Scenario: 三軸都收到
- **GIVEN** mechado 的 `Print` 含 `"Shrinkage Compensation X": 100.4`、`"Shrinkage Compensation Y": 100.4`、`"Shrinkage Compensation Z": 100`
- **WHEN** 執行切片
- **THEN** 寫給引擎的 config 含 `shrinkage_compensation = 1`、`shrinkage_compensation_x = 100.4`、`shrinkage_compensation_y = 100.4`、`shrinkage_compensation_z = 100`

#### Scenario: 只收到一軸
- **GIVEN** mechado 的 `Print` 只含 `"Shrinkage Compensation Z": 99.5`
- **WHEN** 執行切片
- **THEN** 寫給引擎的 config 含 `shrinkage_compensation = 1`、`shrinkage_compensation_z = 99.5`，X 與 Y 為 100

#### Scenario: 中性值也打開開關
- **GIVEN** mechado 的 `Print` 含三軸皆為 100
- **WHEN** 執行切片
- **THEN** 寫給引擎的 config 含 `shrinkage_compensation = 1`，三軸皆為 100

### Requirement: 從 mechado 萃取一般層公差補償並自動打開開關

mechado 的 `Print` 含 `Tolerance Compensation A` 或 `Tolerance Compensation B` 任一鍵且值不是 `null` 時，系統 SHALL 打開一般層公差補償（`tolerance_compensation = 1`），並把值照原樣寫進 `tolerance_compensation_a` 與 `tolerance_compensation_b`。A 是內徑、B 是外徑，單位 mm。系統 MUST NOT 翻轉正負號。沒收到的那一個 SHALL 使用預設值 0。

#### Scenario: 收到 A 與 B，正負號不變
- **GIVEN** mechado 的 `Print` 含 `"Tolerance Compensation A": -0.05`、`"Tolerance Compensation B": 0.02`
- **WHEN** 執行切片
- **THEN** 寫給引擎的 config 含 `tolerance_compensation = 1`、`tolerance_compensation_a = -0.05`、`tolerance_compensation_b = 0.02`

#### Scenario: 只收到 B
- **GIVEN** mechado 的 `Print` 只含 `"Tolerance Compensation B": 0.1`
- **WHEN** 執行切片
- **THEN** 寫給引擎的 config 含 `tolerance_compensation = 1`、`tolerance_compensation_a = 0`、`tolerance_compensation_b = 0.1`

### Requirement: 從 mechado 萃取底部層公差補償並自動打開開關

mechado 的 `Print` 含 `Bottom Tolerance Compensation A` 或 `Bottom Tolerance Compensation B` 任一鍵且值不是 `null` 時，系統 SHALL 打開底部層公差補償（`bottom_tolerance_compensation = 1`），並把值照原樣寫進 `bottom_tolerance_compensation_a` 與 `bottom_tolerance_compensation_b`。系統 MUST NOT 翻轉正負號。底部層的層數 SHALL 沿用 `Print."Bottom Layer Count"`。一般層與底部層的開關 SHALL 各自獨立判斷。

#### Scenario: 收到底部層 A 與 B
- **GIVEN** mechado 的 `Print` 含 `"Bottom Tolerance Compensation A": -0.04`、`"Bottom Tolerance Compensation B": 0.03`、`"Bottom Layer Count": 4`
- **WHEN** 執行切片
- **THEN** 寫給引擎的 config 含 `bottom_tolerance_compensation = 1`、`bottom_tolerance_compensation_a = -0.04`、`bottom_tolerance_compensation_b = 0.03`、`bottom_layer_count = 4`

#### Scenario: 只收到底部層的鍵
- **GIVEN** mechado 的 `Print` 只含 `"Bottom Tolerance Compensation B": 0.03`，不含一般層的鍵
- **WHEN** 執行切片
- **THEN** 寫給引擎的 config 含 `bottom_tolerance_compensation = 1`，且 `tolerance_compensation = 0`

### Requirement: 沒收到補償鍵時維持關閉

mechado 的 `Print` 不含某一組的補償鍵，或該組的鍵值全是 `null` 時，系統 SHALL 讓該組開關維持關閉，數值使用預設值，行為 SHALL 與本變更前相同。系統 MUST NOT 讀取 mechado 中的補償開關鍵（例如 `"Shrinkage Compensation"`），開關只由數值鍵決定。

#### Scenario: 舊版前端不送補償鍵
- **GIVEN** mechado 的 `Print` 不含任何補償鍵
- **WHEN** 執行切片
- **THEN** 寫給引擎的 config 含 `shrinkage_compensation = 0`、`tolerance_compensation = 0`、`bottom_tolerance_compensation = 0`

#### Scenario: 鍵值為 null
- **GIVEN** mechado 的 `Print` 含 `"Shrinkage Compensation X": null`，不含其他收縮補償鍵
- **WHEN** 執行切片
- **THEN** 寫給引擎的 config 含 `shrinkage_compensation = 0`

#### Scenario: mechado 的開關鍵不影響結果
- **GIVEN** mechado 的 `Print` 含 `"Shrinkage Compensation": false` 與 `"Shrinkage Compensation X": 100.4`
- **WHEN** 執行切片
- **THEN** 寫給引擎的 config 含 `shrinkage_compensation = 1`、`shrinkage_compensation_x = 100.4`

### Requirement: execute 開始切片前拒絕 0% 收縮補償

`POST /api/v2/slices/{id}/execute` SHALL 在建立 job 資料夾之前，用最終切片參數（mechado 萃取結果，再加上 snake config 覆蓋）檢查收縮補償。收縮補償打開且任一軸剛好是 0 時，系統 SHALL 回傳 HTTP 422、錯誤碼 `SHRINKAGE_COMPENSATION_INVALID`、`retryable: false`。此時系統 MUST NOT 建立 job 資料夾、MUST NOT 啟動切片，pending job SHALL 保留。這項檢查 SHALL 使用參數規則表中同一條規則，MUST NOT 另寫一套判斷。

#### Scenario: mechado 送來 0%
- **GIVEN** pending job 的 mechado `Print` 含 `"Shrinkage Compensation X": 0`
- **WHEN** 呼叫 execute
- **THEN** 回傳 HTTP 422 `SHRINKAGE_COMPENSATION_INVALID`、`retryable: false`，沒有啟動切片，沒有建立 job 資料夾，pending job 仍在

#### Scenario: 改正後可以再執行
- **GIVEN** 上一個情境被擋下的 pending job，之後透過 `PUT /config` 改送三軸皆為 100.4 的 `prz_config`
- **WHEN** 再次呼叫 execute
- **THEN** 切片正常啟動

#### Scenario: 收縮補償沒打開時不檢查
- **GIVEN** pending job 的 mechado 不含收縮補償鍵
- **WHEN** 呼叫 execute
- **THEN** 切片正常啟動，不因收縮補償回傳 422
