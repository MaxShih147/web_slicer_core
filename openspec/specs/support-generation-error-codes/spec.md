# support-generation-error-codes Specification

## Purpose
定義 `generate-supports` 的結果分類契約——固定順序的五步決策樹、成功／中性／失敗的權威判準（以 stdout/stderr 文字標記為唯一真值來源，不依賴 CLI exit code）、完整的 error code 集合與 validate 訊息對照表，以及 `supportOutcome` API 欄位與 `hasSupportMesh` 的語意。

## Requirements

### Requirement: 支撐生成須捕捉並保存 stdout 與 stderr

支撐生成流程 SHALL 完整捕捉切片引擎 CLI 的 `stdout` 與 `stderr`，兩者皆 MUST 落地為 log，並 MUST 一併提供給結果分類器。系統 MUST NOT 僅依賴 `stderr` 而丟棄 `stdout`。原始輸出 MUST 只保存在使用者的電腦上，MUST NOT 放進 API 回應。

#### Scenario: 同時保存兩個串流
- **WHEN** 系統執行 support-only CLI 命令並結束
- **THEN** `stdout` 與 `stderr` 的完整原文皆被寫入 job 的 log
- **AND** 分類器可讀取到兩個串流的內容

#### Scenario: 失敗時原始輸出可供除錯
- **WHEN** 支撐生成被歸因為 `SUPPORT_GENERATION_FAILED`
- **THEN** 該 job 的資料夾 MUST 包含原始的 `stdout` 與 `stderr` 內容，以及與回應相同的 `traceId`
- **AND** API 回應 MUST NOT 包含原始的 `stdout` 與 `stderr` 內容

### Requirement: 結果分類不得依賴 CLI 的 exit code

結果分類器 SHALL 完全以 `stdout` / `stderr` 的文字標記作為判定依據，且 MUST NOT 將 CLI 的 `returncode` 數值納入任何分類分支條件。

#### Scenario: validate 失敗回傳 exit 0 仍被正確歸因為失敗
- **WHEN** CLI 因 `validate()` 錯誤而以 exit code 0 結束、且 `stderr` 含已知 validate 錯誤訊息
- **THEN** job 狀態為 `FAILED` 並回傳對應的具體 `error_code`
- **AND** 判定結果不因 exit code 為 0 而被誤判為成功

#### Scenario: exit code 非 0 但無可歸因訊息
- **WHEN** CLI 以非 0 exit code 結束、但 `stdout` / `stderr` 皆未命中任何已知標記
- **THEN** job 狀態為 `FAILED` 並回傳 fallback code `SUPPORT_GENERATION_FAILED`

---

### Requirement: 已知 validate 錯誤須歸因為具體 error code

當 `stderr` 命中已知的 `SLAPrint::validate()` 錯誤訊息時，系統 SHALL 將 job 標為 `FAILED` 並回傳對照表定義的具體 `error_code`。比對 MUST 在固定的英文語系下進行（validate 訊息為可翻譯字串）。

對照表 MUST 為支撐與切片共用的單一 `ENGINE_RULES`，MUST NOT 為支撐流程另行維護一份平行表。

#### Scenario: pinhead 直徑過大
- **WHEN** `stderr` 含 `Invalid pinhead diameter`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_HEAD_TOO_WIDE`，`retryable` 為 false

#### Scenario: head penetration 非法
- **WHEN** `stderr` 含 `Invalid Head penetration`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_HEAD_PENETRATION_INVALID`

#### Scenario: 抬升高度過低
- **WHEN** `stderr` 含 `Elevation is too low for object`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_ELEVATION_TOO_LOW`

#### Scenario: 缺少必要支撐點
- **WHEN** `stderr` 含 `Cannot proceed without support points`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_POINTS_REQUIRED`

#### Scenario: 支撐柱底與 pad 間隙衝突
- **WHEN** `stderr` 含支撐柱底部落於物件與 pad 間隙的訊息
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_PAD_GAP_CONFLICT`

#### Scenario: 底墊 brim 過小（本變更新增）
- **WHEN** `stderr` 含 `Pad brim size is too small`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `PAD_CONFIG_INVALID`
- **AND** MUST NOT 退化為 `SUPPORT_GENERATION_FAILED`

#### Scenario: 非支撐專屬的 validate 錯誤落 fallback
- **WHEN** `stderr` 含未被對照表指派專屬代碼的 validate 錯誤（如 `Disabling the 'Use tilt' function`）
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_GENERATION_FAILED`，並保留原始訊息
- **AND** 該訊息在規則表上 MUST 以 `fallback_by_design` 顯式標記

#### Scenario: 曝光時間超出範圍
- **WHEN** `stderr` 含 `xposition time is out of printer profile bounds`，或引擎宣告 `EXPOSURE_TIME_OUT_OF_RANGE`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `EXPOSURE_TIME_OUT_OF_RANGE`
- **AND** 引擎有回報數值時，status 帶出 `error_fields` 與 `error_values`

### Requirement: 模型出界須歸因為 MODEL_OUT_OF_BOUNDS

當 CLI 輸出顯示沒有可列印物件或模型不在成型體積內時，系統 SHALL 將 job 標為 `FAILED` 並回傳 `MODEL_OUT_OF_BOUNDS`。此訊號出現在 `stdout`，分類器 MUST 一併比對 `stdout`。

#### Scenario: 物件完全在成型體積外
- **WHEN** `stdout` 含 `no object is fully inside the print volume`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `MODEL_OUT_OF_BOUNDS`
- **AND** 此情境 MUST NOT 被歸類為 `SUPPORT_NOT_NEEDED`

---

### Requirement: 「不需支撐」須以 stdout 正向標記認定

系統 SHALL 僅在 `stdout` 命中正向標記（`No support/pad mesh generated` 或 `(pad only)`）且未觸發任何失敗歸因時，才將結果判定為中性成功。此時 job 狀態 MUST 為 `COMPLETED`，`hasSupportMesh` MUST 為 false，並以 `supportOutcome` 欄位帶出 `SUPPORT_NOT_NEEDED`。系統 MUST NOT 以「無 STL 檔案」或「無已知錯誤」作為推定中性成功的依據。

#### Scenario: 模型完全自支撐
- **WHEN** `stdout` 含 `No support/pad mesh generated` 且未命中任何失敗標記
- **THEN** job 狀態為 `COMPLETED`，`hasSupportMesh` 為 false，`supportOutcome` 為 `SUPPORT_NOT_NEEDED`

#### Scenario: 僅產生底座、零支撐柱
- **WHEN** `stdout` 含 `(pad only)`
- **THEN** job 狀態為 `COMPLETED`，`hasSupportMesh` 為 false，`supportOutcome` 為 `SUPPORT_NOT_NEEDED`
- **AND** 系統 MUST NOT 因為輸出了含 pad 的 STL 而回報 `hasSupportMesh` 為 true

#### Scenario: 中性結果不阻擋後續切片
- **WHEN** job 以 `SUPPORT_NOT_NEEDED` 完成
- **THEN** 回應以 `success: true` / `COMPLETED` 呈現，而非走錯誤路徑
- **AND** 使用者可繼續進行後續切片流程

---

### Requirement: 「有支撐」須以 stdout 正向標記認定

系統 SHALL 僅在 `stdout` 命中 `(supports only)` 或 `(includes supports and pad)` 時，才將結果判定為含實際支撐柱的正式成功。此時 job 狀態 MUST 為 `COMPLETED`，`hasSupportMesh` MUST 為 true。

#### Scenario: 僅支撐、無底座
- **WHEN** `stdout` 含 `(supports only)`
- **THEN** job 狀態為 `COMPLETED`，`hasSupportMesh` 為 true

#### Scenario: 支撐與底座皆有
- **WHEN** `stdout` 含 `(includes supports and pad)`
- **THEN** job 狀態為 `COMPLETED`，`hasSupportMesh` 為 true

---

### Requirement: 無法歸因者一律 fail-closed

當結果無法命中任何已知的成功、中性或失敗標記時，系統 SHALL 採 fail-closed：job 狀態 MUST 為 `FAILED`，`error_code` 為 `SUPPORT_GENERATION_FAILED`，並保留原始 `stdout` / `stderr`。系統 MUST NOT 在無正向證據時將未知情況推定為成功或中性。

（原本的「寫檔失敗但 exit code 為 0」情境移到下方的「支撐 mesh 寫檔失敗須歸因為 SUPPORT_MESH_EXPORT_FAILED」：寫檔失敗現在有專屬代號，不再是無法歸因。）

#### Scenario: 同時偵測到互斥標記
- **WHEN** `stdout` 同時含成功標記與 `SUPPORT_NOT_NEEDED` 標記（例如非預期的多物件輸出）
- **THEN** 系統走 fail-closed，job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_GENERATION_FAILED`
- **AND** 系統 MUST NOT 任選其一標記作為權威結論

### Requirement: 狀態端點須回傳 error_code 與 supportOutcome

GET 狀態端點 SHALL 對失敗 job 回傳其具體 `error_code`，並對中性完成的 job 於 `COMPLETED` 回應中帶出 `supportOutcome`。這些欄位為向後相容的新增欄位，缺省時 MUST 維持既有行為。

#### Scenario: 失敗 job 回傳具體代碼
- **WHEN** 前端輪詢一個因 `SUPPORT_HEAD_TOO_WIDE` 失敗的 job
- **THEN** 回應為 `success: false`，`code` 為 `SUPPORT_HEAD_TOO_WIDE`

#### Scenario: 中性完成 job 帶出 supportOutcome
- **WHEN** 前端輪詢一個以 `SUPPORT_NOT_NEEDED` 完成的 job
- **THEN** 回應為 `COMPLETED`，含 `supportOutcome` 為 `SUPPORT_NOT_NEEDED`，`hasSupportMesh` 為 false

#### Scenario: 舊 job 缺欄位向後相容
- **WHEN** 讀取一個沒有 `error_code` / `supportOutcome` 欄位的既有 `status.json`
- **THEN** 失敗 job 缺 `error_code` 時回退為 `JOB_FAILED`，完成 job 缺 `supportOutcome` 時不顯示中性提示

---

### Requirement: validate 與 stdout 標記字串須有契約測試

由於分類完全依賴 CLI 的文字輸出，系統 SHALL 建立契約 / golden 測試，直接對 CLI 實際輸出的 validate 訊息與 stdout 標記字串進行斷言，使引擎改版或去識別化改寫改動這些字串時能被測試擋下。

#### Scenario: 標記字串變動被偵測
- **WHEN** CLI 的 stdout 標記（如 `(pad only)`）或 validate 訊息字串被更動
- **THEN** 契約測試失敗，提示分類對照表需同步更新

### Requirement: 支撐點與模型不一致須歸因為 SUPPORT_POINTS_MODEL_MISMATCH

當 CLI 輸出顯示傳入的支撐點清單與當前模型的指紋不符時，系統 SHALL 將 job 標為 `FAILED` 並回傳 `SUPPORT_POINTS_MODEL_MISMATCH`，`retryable` MUST 為 false。此歸因 SHALL 優先於 fail-closed 的 `SUPPORT_GENERATION_FAILED`，使呼叫端能區分「模型已變更」與「支撐生成本身失敗」這兩種本質不同的情況。

此錯誤不可重試的理由是：重試同一組輸入必然得到相同的指紋比對結果，唯一的解法是重新產生支撐點。

#### Scenario: 指紋不符歸因為專屬代碼
- **WHEN** CLI 輸出命中支撐點指紋不符的標記
- **THEN** job 狀態 SHALL 為 `FAILED`，`error_code` SHALL 為 `SUPPORT_POINTS_MODEL_MISMATCH`，`retryable` SHALL 為 false

#### Scenario: 不得落入 fail-closed 的泛用代碼
- **WHEN** CLI 輸出命中支撐點指紋不符的標記且未命中任何其他失敗標記
- **THEN** `error_code` MUST NOT 為 `SUPPORT_GENERATION_FAILED`

#### Scenario: 不得被誤判為中性成功
- **WHEN** CLI 因指紋不符而終止，因此未產出支撐 STL 也未輸出任何正向標記
- **THEN** 此情境 MUST NOT 被歸類為 `SUPPORT_NOT_NEEDED`
- **AND** `hasSupportMesh` SHALL 為 false

### Requirement: 指紋不符的標記須為不可翻譯的原始字串

CLI 用以宣告指紋不符的輸出標記 SHALL 為原始英文字串字面值，MUST NOT 包在 `_u8L()` 或 `I18N::translate` 之內。分類器對此標記的比對 SHALL 與既有標記一致地以英文子字串進行，且 MUST NOT 將 CLI 的 `returncode` 納入判定條件。

#### Scenario: 標記不隨語系改變
- **GIVEN** 引擎在非英文語系下執行
- **WHEN** 發生支撐點指紋不符
- **THEN** 輸出的標記字串 SHALL 與英文語系下完全相同
- **AND** 分類器 SHALL 仍能正確歸因

#### Scenario: 分類不依賴 exit code
- **WHEN** CLI 因指紋不符終止且 `returncode` 為 0
- **THEN** 分類器 SHALL 仍歸因為 `SUPPORT_POINTS_MODEL_MISMATCH`

### Requirement: 指紋不符標記須納入契約測試

指紋不符的標記字串 SHALL 納入既有的契約 / golden 測試，直接對 CLI 實際輸出進行斷言，使該字串被更動時能被測試擋下。

#### Scenario: 標記字串變動被偵測
- **WHEN** CLI 的指紋不符標記字串被更動
- **THEN** 契約測試 SHALL 失敗，並提示分類對照表需同步更新

### Requirement: 支撐點取樣失敗須歸因為專屬 code

當引擎回報支撐點產生器自身失敗時，系統 SHALL 回傳 `SUPPORT_POINT_SAMPLING_FAILED`，MUST NOT 退化為 `SUPPORT_GENERATION_FAILED`。引擎在此情況已提供可行的修正建議（調整模型角度），該建議 MUST 保留在 `detail` 中。

#### Scenario: 支撐點產生器失敗
- **WHEN** 輸出含 `SLA support point generator has failed.`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_POINT_SAMPLING_FAILED`
- **AND** `detail` 保留引擎原始訊息

### Requirement: 收縮補償為零須歸因為專屬 code

當引擎因物件轉換矩陣不可逆（零縮放或零收縮補償）而中止時，系統 SHALL 回傳 `SHRINKAGE_COMPENSATION_INVALID`。收縮補償為使用者可調欄位，此情況可被觸發。

#### Scenario: 收縮補償設為 0
- **WHEN** 輸出含 `the object transform is not invertible`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SHRINKAGE_COMPENSATION_INVALID`
- **AND** MUST NOT 靜默結束或退化為 fallback

### Requirement: 支撐 mesh 寫檔失敗須歸因為 SUPPORT_MESH_EXPORT_FAILED

支撐專用模式下，引擎無法寫出 `*_support.stl` 時 SHALL 在 stdout 輸出 `code` 為 `SUPPORT_MESH_EXPORT_FAILED` 的結構化錯誤行，stderr 照舊印 `Failed to export support mesh to <path>`，並以非 0 的 exit code 結束。分類器 SHALL 將其歸因為 `SUPPORT_MESH_EXPORT_FAILED`，代號與英文字串任一命中即可。

切片模式下同一個寫檔失敗 MUST NOT 讓切片失敗：`.sl1` 在寫支撐 STL 之前已完成，支撐 STL 只供 UI 顯示（與同檔預覽 ZIP 寫檔失敗的處理一致）。

#### Scenario: 新版引擎寫檔失敗
- **WHEN** 支撐專用模式下 `*_support.stl` 無法寫入
- **THEN** stdout 含 `PHZ_ERROR` 行，`code` 為 `SUPPORT_MESH_EXPORT_FAILED`
- **AND** exit code 不為 0
- **AND** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_MESH_EXPORT_FAILED`
- **AND** 此情境 MUST NOT 被歸類為 `SUPPORT_NOT_NEEDED`

#### Scenario: 舊版引擎只有英文字串
- **WHEN** `stderr` 含 `Failed to export support mesh`、無支撐 STL、無結構化錯誤行
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_MESH_EXPORT_FAILED`

#### Scenario: 切片模式不受影響
- **WHEN** 切片模式（`--export-sla --export-support-stl`）下 `*_support.stl` 無法寫入
- **THEN** `.sl1` 照常產出，exit code 為 0，stdout MUST NOT 含 `PHZ_ERROR` 行
- **AND** 切片結果判定為成功

### Requirement: 支撐生成引擎逾時須終止並以 SUPPORT_GENERATION_FAILED 回報

支撐生成（`generate-supports` 觸發的 support-only CLI 命令）的引擎子程序 SHALL 有 120 秒的執行上限。超過上限時：

- 系統 SHALL 強制終止該子程序，並等待它結束、回收其輸出管線，MUST NOT 留下仍在執行的引擎程序。
- 若程序在判定逾時與終止之間已自行結束，系統 MUST NOT 因此拋出例外。
- job 狀態 SHALL 為 `FAILED`，`error_code` 為 `SUPPORT_GENERATION_FAILED`，錯誤訊息 MUST 說明引擎因超過時限而被終止。
- 終止前已取得的 `stdout` 與 `stderr` SHALL 寫入 job 的 log，且 log 中 MUST 註明引擎是被 agent 終止的。
- 這次終止 MUST NOT 被當成引擎當機通報給 Launcher。
- 該 job 結束後，引擎佇列 SHALL 立即可以執行下一個工作。

逾時上限 SHALL 只套用在支撐生成。切片、鏤空、切割、匯出支撐點，以及其他執行 CLI 的流程 MUST NOT 被加上逾時，其行為 SHALL 與本變更前完全相同。

本 agent 行程被取消（例如伺服器關閉）而支撐生成仍在執行時，系統 SHALL 一併終止該引擎子程序。

#### Scenario: 引擎卡住超過 120 秒
- **GIVEN** 支撐生成的引擎子程序一直沒有結束
- **WHEN** 從子程序啟動起算超過 120 秒
- **THEN** 該子程序被終止，且系統等待它結束後才繼續
- **AND** job 狀態為 `FAILED`，`error_code` 為 `SUPPORT_GENERATION_FAILED`
- **AND** 錯誤訊息說明引擎因超過時限而被終止

#### Scenario: 後續工作不再被卡住
- **GIVEN** 工作 A 的支撐生成引擎卡住，工作 B 的支撐生成已送出並在佇列中等待
- **WHEN** 工作 A 的引擎因逾時被終止
- **THEN** 工作 A 為 `FAILED`
- **AND** 工作 B 接著開始執行，並依它自己的結果完成
- **AND** 任何時刻同時執行中的引擎工作 MUST NOT 超過一個

#### Scenario: 時限內完成不受影響
- **WHEN** 支撐生成的引擎在 120 秒內結束
- **THEN** 結果分類、job 狀態、log 內容與本變更前完全相同

#### Scenario: 程序剛好在終止前自行結束
- **GIVEN** 逾時已被判定，但引擎在系統送出終止指令前剛好自行結束
- **WHEN** 系統嘗試終止它
- **THEN** 系統 MUST NOT 拋出例外
- **AND** job 仍依逾時的規則標記為 `FAILED`、`SUPPORT_GENERATION_FAILED`

#### Scenario: 逾時的 log 可供除錯
- **WHEN** 支撐生成因逾時被終止
- **THEN** job 的 stderr log 末尾含一行說明引擎被 agent 在 120 秒後終止
- **AND** 終止前已取得的輸出也在 log 中

#### Scenario: 不誤報為當機
- **GIVEN** Launcher 的當機測試模式已開啟
- **WHEN** 支撐生成因逾時被終止
- **THEN** 系統 MUST NOT 寫出引擎當機的通知檔

#### Scenario: 其他 CLI 流程不加逾時
- **WHEN** 鏤空、切割、匯出支撐點或切片的引擎執行超過 120 秒
- **THEN** 系統 MUST NOT 終止它，繼續等待它自行結束

### Requirement: 支撐流程須保留引擎的模型與底座錯誤碼

支撐流程中，引擎回報 `INVALID_MODEL`、`MODEL_MESH_UNSLICEABLE` 或 `PAD_GENERATION_FAILED` 時，job 的 `error_code` SHALL 為該錯誤碼，MUST NOT 改成 `SUPPORT_GENERATION_FAILED`。

#### Scenario: 面積為零的模型
- **WHEN** 引擎對只有一個零面積三角形的模型回報 `INVALID_MODEL`
- **THEN** `error_code` 為 `INVALID_MODEL`

#### Scenario: 模型比一層還薄
- **WHEN** 引擎對厚度 0.01 mm 的薄片回報 `MODEL_MESH_UNSLICEABLE`
- **THEN** `error_code` 為 `MODEL_MESH_UNSLICEABLE`

#### Scenario: 底座失敗
- **WHEN** 引擎回報 `PAD_GENERATION_FAILED`
- **THEN** `error_code` 為 `PAD_GENERATION_FAILED`

### Requirement: 匯出支撐點失敗須記錄錯誤碼

匯出支撐點沒有產生檔案時，系統 SHALL 使用與產生支撐相同的規則找出原因，並把 `error_code`、`error_fields` 與 `error_values` 寫入 job。找不到原因時 SHALL 使用 `SUPPORT_GENERATION_FAILED`。有產生檔案時 SHALL 維持成功。

#### Scenario: 引擎說明原因
- **WHEN** 匯出支撐點沒有產生檔案，且引擎宣告 `MODEL_MESH_UNSLICEABLE`
- **THEN** job 狀態為 `FAILED`，`error_code` 為 `MODEL_MESH_UNSLICEABLE`

#### Scenario: 沒有檔案也沒有原因
- **WHEN** 匯出支撐點沒有產生檔案，輸出也沒有可辨識的原因
- **THEN** `error_code` 為 `SUPPORT_GENERATION_FAILED`

### Requirement: 支撐流程不檢查成型範圍

產生支撐與匯出支撐點時，呼叫端不提供印表機尺寸，設定中只有預設的 120 × 68 mm。系統 MUST NOT 用這個預設值要求引擎檢查成型範圍。

#### Scenario: 大型印表機的模型
- **WHEN** 以 130 mm 寬的模型產生支撐，呼叫端沒有提供印表機尺寸
- **THEN** 支撐正常產生，MUST NOT 回報 `MODEL_OUT_OF_BOUNDS`
