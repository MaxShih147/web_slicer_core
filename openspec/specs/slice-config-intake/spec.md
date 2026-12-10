# slice-config-intake Specification

## Purpose

定義切片 job 的 config 接收與萃取流程：`POST /slices` 的請求結構（完整 mechado config + 頂層 center）、後端單一真相萃取器（mechado → SLAConfig，含 Bed Size 索引標準與刻度防呆）、execute 階段的 base/override 合併優先權、以及 `download.prz` 的 optional config/preview fallback。目標是讓前端只送一份 mechado config，後端成為唯一的切片參數萃取真相來源。
## Requirements
### Requirement: 後端從完整 mechado config 萃取 SLAConfig 切片參數

系統 SHALL 提供 `_extract_sla_from_mechado()`，從三段式（`Machine` / `Print` / `Advanced`）的完整 mechado config 萃取出 `SLAConfig` 所需的切片參數。萃取 SHALL 涵蓋 `Machine` 與 `Advanced` 區段（非僅 `Print`）。其中 `display_width` SHALL 取自 `Machine.bed_size[2]`、`display_height` SHALL 取自 `Machine.bed_size[3]`；`display_pixels_x/y` SHALL 取自 `Machine.image_size[0]/[1]`。`Advanced.Anti-aliasing Level` 與 `Advanced.Image Blur Pixel` 在 mechado 中已為後端刻度，萃取時 SHALL 直接複製、MUST NOT 再套任何 UI→backend 刻度轉換。`printer_model` SHALL 取自 `Machine.machine_type`。任一來源欄位缺失時，該欄位 SHALL 留給 `SLAConfig` 預設值且 MUST NOT 拋錯。

`blur` 的取值 SHALL 額外受 `Advanced."Image Blur"` 布林開關閘控，採三態語意：

| `Advanced."Image Blur"` | `blur` 取值 |
| --- | --- |
| `false` | SHALL 為 `0`（覆寫 `Image Blur Pixel`，不論其值為何） |
| `true` | SHALL 直接複製 `Image Blur Pixel` |
| 鍵不存在 | SHALL 直接複製 `Image Blur Pixel`（向後相容） |

> **NOTE（開關閘控與刻度轉換正交）**：`Advanced."Image Blur"` 是**啟用與否**的開關，`Advanced."Image Blur Pixel"` 是**強度刻度**。閘控只決定「要不要套用」，MUST NOT 被解讀為對刻度做任何轉換——「直接複製、不得二次刻度轉換」的原有約束在開關為 `true` 或缺失時完全不變。

> **NOTE（AA Level 顯示值 vs 控制值，本變更範圍邊界）**：此處萃取的 `anti_aliasing_level` 為**切片控制值（Prusa 刻度 0/1/2）**，僅供 `SLAConfig` 與底層 prusa_slicer_fork 使用，**不代表也不負責** PRZ 最終呈現給使用者的顯示內容。DS-online 網頁的使用者選項為顯示刻度 `2/4/8`，且前端在寫入 mechado 時已壓成控制刻度 `0/1/2`。「在 PRZ 顯示原始值 2/4/8」屬未來需求，本變更不處理（見 design.md「Future Works FW1」）。

#### Scenario: 完整 Machine/Advanced 萃取出正確數值
- **WHEN** 收到 mechado config 含 `Machine.bed_size = [0.0, 0.0, 134.0, 75.0]`、`Machine.image_size = [3840, 2160]`、`Machine.machine_type = "sonic_4k_2022"`、`Print.Layer Height = 0.05`、`Advanced.Anti-aliasing Level = 2`、`Advanced.Grey Level = 0`、`Advanced.Image Blur Pixel = 1`（未含 `Advanced."Image Blur"` 鍵）
- **THEN** 萃取結果 SHALL 為 `display_width == 134.0`、`display_height == 75.0`（取 `bed_size[2]`/`[3]`，非 `[0]`/`[1]`）
- **AND** `display_pixels_x == 3840`、`display_pixels_y == 2160`
- **AND** `layer_height == 0.05`、`printer_model == "sonic_4k_2022"`
- **AND** `anti_aliasing_level == 2`（直接複製後端刻度，未被轉成 8 或其他值）
- **AND** `gray_level == 0`、`blur == 1`（開關鍵缺失 → 直接複製，向後相容）

#### Scenario: AA Level 不得二次轉換
- **WHEN** mechado `Advanced.Anti-aliasing Level == 1`（後端刻度）
- **THEN** 萃取出的 `anti_aliasing_level` SHALL 等於 `1`
- **AND** 該值 MUST NOT 被 `antiAliasingLevelUiToBackend` 或任何刻度轉換改動（不得變成 4 或 0）

#### Scenario: mechado 缺欄位退回預設且不報錯
- **WHEN** mechado config 缺少 `Advanced` 整個區段
- **THEN** 萃取 SHALL 成功（不拋錯）
- **AND** `anti_aliasing_level`、`gray_level`、`blur` SHALL 等於 `SLAConfig` 對應欄位的預設值

#### Scenario: Image Blur 開關為 false 時 blur 歸零
- **WHEN** mechado config 含 `Advanced."Image Blur" = false` 且 `Advanced."Image Blur Pixel" = 1`
- **THEN** 萃取出的 `blur` SHALL 等於 `0`
- **AND** `generate_config_ini()` 寫出的 INI SHALL 含 `blur = 0` 一行
- **AND** `anti_aliasing`、`anti_aliasing_level`、`gray_level` MUST NOT 受此開關影響

#### Scenario: Image Blur 開關為 false 時忽略任何非零強度
- **WHEN** mechado config 含 `Advanced."Image Blur" = false` 且 `Advanced."Image Blur Pixel" = 3`
- **THEN** 萃取出的 `blur` SHALL 等於 `0`（開關優先於強度，MUST NOT 取 `3`）

#### Scenario: Image Blur 開關為 true 時維持直接複製
- **WHEN** mechado config 含 `Advanced."Image Blur" = true` 且 `Advanced."Image Blur Pixel" = 2`
- **THEN** 萃取出的 `blur` SHALL 等於 `2`（直接複製，MUST NOT 套用任何刻度轉換）

### Requirement: center 位移換算保證「UI 擺放 = 圖檔位置」

`POST /api/v2/slices` SHALL 接受獨立頂層欄位 `center: Optional[List[float]]`（per-job 幾何位移）。萃取時若提供 `center = [x, y]`，最終 `SLAConfig.center_x` SHALL 等於 `center[0] + display_width / 2`、`center_y` SHALL 等於 `center[1] + display_height / 2`，其中 `display_width`/`display_height` 來自同一份 mechado 的 `bed_size[2]`/`[3]`。`center` MUST NOT 被寫入 mechado config 內部（保持 profile 純淨）。

#### Scenario: center 換算為絕對座標
- **WHEN** `center = [10.0, -5.0]` 且 mechado `bed_size = [0.0, 0.0, 134.0, 75.0]`
- **THEN** `SLAConfig.center_x` SHALL 等於 `77.0`（`10 + 134/2`）
- **AND** `SLAConfig.center_y` SHALL 等於 `32.5`（`-5 + 75/2`）

#### Scenario: 未提供 center 時不覆寫預設
- **WHEN** `POST /slices` 未提供 `center` 欄位
- **THEN** 萃取結果 MUST NOT 含 `center_x` / `center_y`
- **AND** `SLAConfig` 的 `center_x` / `center_y` SHALL 使用其預設值（顯示中心）

### Requirement: execute 以 mechado 萃取為 base、snake config 欄位級覆蓋

`execute_slice_job` SHALL 以 `_extract_sla_from_mechado(prz_config, center)` 結果為 base，再以 `PUT /config` 傳入的 snake-case config 進行**欄位級覆蓋**（last-write-wins），組裝最終 `SLAConfig`。只送 mechado 的新流程 SHALL 得到純萃取結果；缺 mechado 而僅有 snake config 的舊流程 SHALL 與變更前 `_convert_v2_config_to_sla(snake)` 行為一致。

#### Scenario: 新流程只送 mechado
- **WHEN** job 僅有 `prz_config`（mechado）與 `center`、無 `PUT /config` 的 snake config
- **THEN** 最終 `SLAConfig` SHALL 完全來自 mechado 萃取結果
- **AND** 切片 SHALL 正常啟動

#### Scenario: PUT snake config 欄位級覆蓋 mechado 萃取
- **WHEN** mechado 萃取得 `layer_height == 0.05`，且其後 `PUT /config` 送入 `{"layer_height": 0.10}`
- **THEN** 最終 `SLAConfig.layer_height` SHALL 等於 `0.10`（PUT 覆蓋 POST 萃取）
- **AND** 其餘未被 snake config 提供的欄位 SHALL 維持 mechado 萃取值

#### Scenario: 舊前端流程相容
- **WHEN** 舊前端流程為 `POST`（空 config、無 mechado）→ `PUT`（snake config）→ `execute`
- **THEN** 最終 `SLAConfig` SHALL 與變更前由 `_convert_v2_config_to_sla(snake)` 產生的結果一致
- **AND** API MUST NOT 因新增 `center` 欄位而對舊請求回傳 422 或其他錯誤

### Requirement: download.prz 的 config 與 preview 改為 optional 並支援降級

`POST /api/v2/slices/{id}/download.prz` SHALL 接受空的或省略的 config body 與 preview。當 body 未提供 config 時，系統 SHALL 從該 job 已持久化的 `prz_config.json` 讀取 mechado config 來生成 PRZ。當 body 顯式提供 config 時，SHALL 以 body 為優先。preview 圖片未提供時 SHALL 沿用既有預設行為而不致失敗。

#### Scenario: body 為空時從 prz_config.json 降級生成
- **WHEN** job 已完成切片且存在 `prz_config.json`，而 `download.prz` 的 request body 為空（未提供 config）
- **THEN** 系統 SHALL 從 `prz_config.json` 讀取 mechado config
- **AND** SHALL 成功生成並回傳 PRZ 檔案
- **AND** PRZ 的 print-time 與位置參數 SHALL 與該 mechado 一致

#### Scenario: body 顯式提供 config 時以 body 為優先
- **WHEN** `download.prz` 的 request body 顯式提供完整 mechado config
- **THEN** 系統 SHALL 以 body 的 config 生成 PRZ（不使用 `prz_config.json`）

#### Scenario: 缺 preview 不致失敗
- **WHEN** `download.prz` 未提供 `preview_small` / `preview_large`
- **THEN** PRZ 生成 SHALL 成功完成（沿用既有預設 preview 行為）

### Requirement: 舊版扁平 config 轉換亦須尊重 Image Blur 開關

`_convert_v2_config_to_sla()`（舊前端流程使用的扁平 DS-Online config 轉換器）SHALL 與 `_extract_sla_from_mechado()` 採用**相同的三態閘控語意**處理 `blur`：頂層鍵 `"Image Blur"` 為 `false` 時 `blur` SHALL 為 `0`；為 `true` 或鍵不存在時 SHALL 直接複製 `"Image Blur Pixel"`。

兩個轉換器對同一組輸入語意 MUST NOT 產生不一致的 `blur` 值——否則 `execute_slice_job` 的「base(mechado) ← override(snake)」合併會依請求順序產生不可預期的結果。

#### Scenario: 扁平 config 的開關為 false
- **WHEN** 扁平 config 含 `{"Image Blur": false, "Image Blur Pixel": 1}`
- **THEN** 轉換出的 `SLAConfig.blur` SHALL 等於 `0`

#### Scenario: 扁平 config 未帶開關鍵時行為不變
- **WHEN** 扁平 config 含 `{"Image Blur Pixel": 1}` 而未含 `"Image Blur"` 鍵
- **THEN** 轉換出的 `SLAConfig.blur` SHALL 等於 `1`（與本變更前行為一致）

#### Scenario: 兩個轉換器對同一語意產生相同結果
- **WHEN** 以語意等價的輸入分別餵給 `_extract_sla_from_mechado()`（`Advanced."Image Blur" = false`、`Advanced."Image Blur Pixel" = 1`）與 `_convert_v2_config_to_sla()`（`{"Image Blur": false, "Image Blur Pixel": 1}`）
- **THEN** 兩者輸出的 `blur` SHALL 相等

### Requirement: 儲存設定當下即驗證

`PUT /config` SHALL 在收下設定的當下套用參數規則表，MUST NOT 原封不動接受後等到 execute 才失敗。

驗證 MUST 與 `POST /api/v2/support-params/validate` 共用同一份 `param_rules.py`，MUST NOT 另寫一套判斷。

#### Scenario: 存入違規設定
- **WHEN** 呼叫 `PUT /config` 送出違反規則的支撐參數
- **THEN** 回應 HTTP 422、`retryable` 為 false、訊息含欄位名
- **AND** 該設定 MUST NOT 被存下

#### Scenario: 存入合法設定
- **WHEN** 送出合法設定
- **THEN** 行為與本變更前完全相同

#### Scenario: 規則只有一份
- **WHEN** 新增一條參數規則
- **THEN** `PUT /config` 與 `/validate` 兩處 MUST 同時生效，無需分別修改

### Requirement: 建立工作時即驗證初始設定

`POST /api/v2/slices` 若帶有 `config`，系統 SHALL 在建立工作之前，以與其他 v2 入口相同的轉換流程（DS-Online 欄位名對應到 `SLAConfig` 欄位）建立一次 `SLAConfig` 來驗證它。驗證失敗時：

- 系統 SHALL 回傳 HTTP 422、`retryable: false`，錯誤碼依「參數錯誤須回 422 而非 500」的規則決定（支撐連接長度或底座直徑違規為 `SUPPORT_PARAM_INVALID`，其他欄位為 `CONFIG_VALIDATION_ERROR`）。
- 系統 MUST NOT 建立工作。回應 MUST NOT 含 `jobId`，待處理工作清單 MUST NOT 留下任何項目。

`config` 的結構若讓轉換流程無法處理（例如 `"Print": null`、`"Print"` 是字串、`center` 含非數值），系統 SHALL 同樣回傳 HTTP 422 `CONFIG_VALIDATION_ERROR`，訊息指明設定結構不合法，且 MUST NOT 建立工作。系統 MUST NOT 因此回傳 HTTP 500，也 MUST NOT 略過驗證而建立工作（否則藏在其中的違規值會進入待處理工作）。

此處 SHALL 只做 `SLAConfig` 欄位驗證，MUST NOT 套用 `param_rules.py` 的參數規則表。原因是部分規則（例如相對密度為 0 時須有手動支撐點）需要建立工作之後才會送來的資料，建立當下判斷會誤擋。

驗證 MUST NOT 改動要存下的 `config` 內容；驗證通過時存下的 `config` SHALL 與請求送來的完全相同。

`config` 缺省或為空物件時，行為 SHALL 與本變更前相同。`prz_config` 與 `center` 不在本需求的驗證範圍內。

#### Scenario: 初始設定的連接長度為 0
- **WHEN** 呼叫 `POST /api/v2/slices`，`config` 為 `{"support_max_bridge_length": 0}`
- **THEN** 回應 HTTP 422，錯誤碼為 `SUPPORT_PARAM_INVALID`
- **AND** `data.errors[]` 含 `loc` 為 `["support_max_bridge_length"]` 的項目
- **AND** 回應 MUST NOT 含 `jobId`
- **AND** 待處理工作數量與呼叫前相同

#### Scenario: 初始設定的底座直徑為 NaN
- **WHEN** 呼叫 `POST /api/v2/slices`，請求本體的 JSON 寫著 `"config": {"support_base_diameter": NaN}`
- **THEN** 回應 HTTP 422，錯誤碼為 `SUPPORT_PARAM_INVALID`
- **AND** MUST NOT 建立工作

#### Scenario: 初始設定的其他欄位違規
- **WHEN** 呼叫 `POST /api/v2/slices`，`config` 為 `{"pad_wall_slope": 35}`
- **THEN** 回應 HTTP 422，錯誤碼為 `CONFIG_VALIDATION_ERROR`
- **AND** MUST NOT 建立工作

#### Scenario: DS-Online 欄位名一樣會被轉換後驗證
- **WHEN** 呼叫 `POST /api/v2/slices`，`config` 為 `{"Layer Height": "abc"}`（DS-Online 欄位名，轉換後對應 `layer_height`，值無法轉成數字）
- **THEN** 回應 HTTP 422，錯誤碼為 `CONFIG_VALIDATION_ERROR`
- **AND** 訊息含 `layer_height`
- **AND** MUST NOT 建立工作

#### Scenario: 設定結構不合法
- **WHEN** 呼叫 `POST /api/v2/slices`，`config` 為 `{"Print": null}`
- **THEN** 回應 HTTP 422，錯誤碼為 `CONFIG_VALIDATION_ERROR`，MUST NOT 為 HTTP 500
- **AND** 訊息說明設定結構不合法
- **AND** MUST NOT 建立工作

#### Scenario: 不套用參數規則表
- **WHEN** 呼叫 `POST /api/v2/slices`，`config` 為 `{"supports_enable": true, "support_points_density_relative": 0}`
- **THEN** 工作建立成功，回應含 `jobId`

#### Scenario: Link Distance 為 0 可建立工作
- **WHEN** 呼叫 `POST /api/v2/slices`，`config` 為 `{"support_max_pillar_link_distance": 0}`
- **THEN** 工作建立成功

#### Scenario: 合法設定原樣存下
- **WHEN** 呼叫 `POST /api/v2/slices`，`config` 含合法的支撐參數與 DS-Online 欄位名
- **THEN** 工作建立成功
- **AND** 待處理工作存下的 `config` 與請求送來的內容完全相同

#### Scenario: 不帶設定
- **WHEN** 呼叫 `POST /api/v2/slices`，不帶 `config`（或 `config` 為空物件）
- **THEN** 行為與本變更前完全相同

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
