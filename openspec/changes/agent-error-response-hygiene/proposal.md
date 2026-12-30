# Proposal

## Why

agent 的錯誤回應會把原始錯誤文字原樣放進 `message`：引擎的 stdout／stderr、Python 例外字串，其中可能有使用者電腦上的檔案路徑。2026-12-30 以 `release/v1.0.8` 實測，未處理例外的訊息（含路徑）會直接出現在回應裡。

同一個失敗每次查詢都會得到不同的 `traceId`，所以使用者回報的 `traceId` 對不回任何 log。另外，出貨的 agent 仍開放 `/docs`、`/redoc`、`/openapi.json`，三者都回 200。

本 change 取代未提交的草稿 `deid-user-visible-surfaces`（2026-12-01）。引擎改為 kuroshio 後，該草稿的打包檢查、事件檢視器取證與法遵包項目不再適用，只留下與引擎無關的這兩項。

## What Changes

- 錯誤回應的 `message` 與工作狀態的 `error` 只使用 agent 自己寫的文字，不含引擎輸出或例外字串。
- 原始錯誤文字改存在本機：工作的錯誤存在該工作的資料夾，其他錯誤寫入 agent log。
- 每次失敗只有一個 `traceId`。它在失敗當下產生並保存，重複查詢會得到相同的值，也能在本機找到對應的原始文字。
- API 文件頁預設關閉。開發者設定 `AGENT_ENABLE_API_DOCS=1` 時才開啟。
- `code`、HTTP status、`retryable`、`fields`、`values`、`reason`、`errors` 都不變。

## 非目標

- 不新增或修改錯誤碼，也不改分類規則。
- 不改 DS-Online。畫面文字由 `code` 對應四語系，不使用 `message`。
- 不改參數驗證錯誤的說明（例如哪個欄位超出範圍），那是 agent 自己的文字。
- 不處理打包檢查、事件檢視器取證與法遵文件。
- 不列入 1.0.8。

## Capabilities

### New Capabilities

- `agent-error-response-hygiene`：錯誤回應的文字來源、`traceId` 與本機紀錄的對應，以及 API 文件頁的開關。

### Modified Capabilities

- `support-generation-error-codes`：支撐生成失敗的原始輸出改為保存在本機，不再放進回應。
- `slicing-error-codes`：挖空與切割失敗的引擎原文改為保存在本機，不再放進回應。
- `pad-global-params`：底墊參數被引擎拒絕時，API 使用者以錯誤碼得知原因，不再取得引擎原文。

## Impact

- **程式**：`agent/errors.py`、`agent/jobs.py`、`agent/api_v2.py`、`agent/main.py`、`agent/sla_operations.py`、`agent/slicing_classifier.py`、`agent/support_classifier.py`、`agent/auto_process.py`、`agent/compute_process.py`。
- **API**：只有 `message`／`error`／v1 `detail` 的文字改變，以及同一失敗的 `traceId` 變成固定。
- **測試**：比對錯誤原文的測試要改為比對 `code` 或本機紀錄。
- **除錯**：開發者不能再從 DevTools 或 `dev-interface` 看到引擎原文，要到工作資料夾或 agent log 查。
- **文件**：`README.md` 的 API Docs 一列要註明開啟方式。
