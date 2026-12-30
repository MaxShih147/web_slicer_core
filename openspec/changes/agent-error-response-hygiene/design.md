# Design

## Context

動機見 proposal.md 的 Why。以下是 2026-12-30 的 `dev`（`42b2d74`）現況。

**原始文字進入回應的途徑**

| 途徑 | 位置 |
|---|---|
| 未處理例外 | `main.py` 的 `global_exception_handler` 呼叫 `internal_error(str(exc))` |
| v2 端點自行攔截的例外 | `api_v2.py` 有 12 處 `internal_error(str(exc))` |
| 工作失敗 | `status.json` 的 `error` 經 `_error_from_status()`、`_require_completed()` 傳給錯誤工廠，成為 `message` |
| 工作狀態查詢 | `get_slice_job_status()` 的 `error` 欄位 |
| 一鍵批次 | `auto_process._fail()` 的 `message` |
| v1 端點 | `HTTPException(detail=f"...{e}")`，例如儲存檔案失敗 |

寫進 `status.json` 的原始文字來自三處：分類器（`_raw_appendix()`、`_with_engine_lines()`、`err.strip()`）、`OperationResult.error`，以及 `jobs.py` 等處的 `error=str(e)`。

**traceId**：`APIError` 每次建構都產生新值。工作失敗的錯誤在查詢時才建構，所以每次都不同。`APIError.__reduce__` 也沒有帶上 `trace_id`，從運算子行程傳回時會換成新值。

**已有的本機紀錄**：引擎輸出已寫入工作資料夾，例如 `stderr_support.log`、`stdout_support.log`、`stderr_slice.log`、`stderr_hollow.log`、`stderr_cut.log`。未處理例外寫到系統暫存目錄的 `boolean_error.log`，沒有 `traceId`。agent 的標準 log 由 Launcher 存成 `backend.log`。

**前端**：DS-Online 只用 `code` 決定畫面文字。例外是 ortho 流程，在回應不是標準格式時會取用 `detail`；v2 回應沒有 `detail`，所以前端不用改。

## Goals / Non-Goals

**Goals**

- 新增的錯誤路徑預設就是安全的，不靠每個呼叫點自己清理。
- 分類器仍讀到完整的引擎輸出，錯誤碼結果不變。

**Non-Goals**

- 不用關鍵字過濾。過濾只能擋已知字串，擋不住路徑與未來的訊息。
- 不改 `_require_completed()` 一律回 `JOB_FAILED` 的行為。那會改變錯誤碼，屬於另一個 change。

## Decisions

### D1：公開文字與原始文字分成兩個欄位

`APIError` 分成 `message`（會送出）與 `log_detail`（只留在本機；不叫 `detail`，以免和既有的 `details` 混淆）。錯誤工廠的 `detail` 參數改名為 `log_detail`，不再成為 `message`，回應使用工廠既有的預設文字。`internal_error()` 也改用固定文字。需要送出特定句子時，呼叫端以 `error_for(code, message=…)` 明確指定。

所有失敗狀態都由 `jobs.failure_record()` 產生，包括自行寫入 `status.json` 的 ortho 流程。

`status.json` 的 `error` 只存公開文字，另外新增 `error_detail` 與 `trace_id`。

agent 自己寫的完整句子仍可作為公開文字，例如「引擎超過時限而被終止」、工作被取消或中斷的原因。`support-generation-error-codes` 要求逾時訊息說明原因，所以不能只依錯誤碼給固定文字。

- 不採用「在每個呼叫點清洗」：呼叫點很多，新增時容易漏掉。

### D2：traceId 在失敗當下產生並保存

寫入失敗狀態時產生 `trace_id`，與 `error_detail` 一起存入 `status.json`。之後建構 `APIError` 時沿用。`__reduce__` 一併帶上 `trace_id` 與 `log_detail`。

非工作錯誤（含端點自行攔截後改丟 `APIError` 的）由 `main.py` 的 exception handler 以 agent logger 記錄 `traceId`、請求路徑與 traceback，並停止寫入 `boolean_error.log`。這樣內容會進入 Launcher 保存的 `backend.log`，不必到系統暫存目錄找。

- 不採用「只回傳工作編號」：非工作錯誤沒有工作編號。

### D3：舊的 status.json 視為含有原始文字

沒有 `trace_id` 的失敗紀錄是舊版寫的，`error` 可能是原始文字。讀取時不送出它，改用該錯誤碼的預設文字，並產生 `trace_id` 寫回檔案。原本的 `error` 移到 `error_detail`，不刪除。

### D4：API 文件頁預設關閉

建立 app 時，`/docs`、`/redoc`、`/openapi.json` 預設不註冊；`AGENT_ENABLE_API_DOCS=1` 時才註冊。`local-library-service` 的文件頁已經預設關閉，做法一致。

- 不採用「偵測是否為打包版」：現有的環境變數各有用途，不適合兼作模式旗標；預設關閉也比較安全。

### D5：用測試守住邊界

測試以一段獨特的標記字串當作引擎輸出與例外訊息，觸發每一種途徑，再確認回應裡找不到它。這樣不必維護品牌關鍵字清單。

## Risks / Trade-offs

- [開發時看不到原文，除錯變慢] → 原文與 `traceId` 都在工作資料夾或 agent log；README 寫明查法。
- [`dev-interface` 會把 `message` 顯示在畫面上] → 它是內部開發工具，改完後只會看到錯誤碼與固定文字，原文到工作資料夾查。DS-Online 的畫面不使用 `message`。
- [既有規格要求回傳原文] → 三份規格在本 change 一併修改，避免互相矛盾。
- [漏掉某條途徑] → 測試涵蓋 Context 表中的每一列。
- [工作資料夾被清理後查不到原文] → 與現有引擎 log 的保留期限相同，不另外處理。

## Migration Plan

1. agent 可單獨更新，前端不需同步發版。
2. 回復時還原 commit 即可。舊版會忽略 `status.json` 新增的欄位。
