## Context

- 工作資料夾是 `JOBS_DIR/<job_id>/`，狀態在其中的 `status.json`。打包版由 Launcher 以 `BUNDLE_JOBS_DIR` 指到 `<userData>/agent/jobs`。
- 工作有三種存在方式：只在 `_pending_jobs`（記憶體，還沒有資料夾）、兩者都有（例如產生支撐之後）、只有資料夾（已執行）。
- `_pending_jobs` 的項目只在 `execute`／`ortho-process` 時移除。產生支撐的工作會一直留到 agent 重啟，而 agent 常駐在系統匣，可能連續執行數週。
- 啟動時 `interrupt_unfinished_jobs()` 已把上次沒做完的工作標為失敗，所以啟動後磁碟上的 `pending`／`processing` 都屬於這次執行。這會改寫 `status.json`，因此被中斷的工作從重啟時重新計算期限。每個工作只會發生一次，可以接受。
- 使用工作編號的路由有三組：`/api/v2/slices/{job_id}…`、`/api/v2/auto-process/{job_id}…`（一鍵處理）與 `/api/jobs/{job_id}…`（下載結果檔，直接註冊在 `app` 上）。
- 模型存放區（`JOBS_DIR/.model_store`）有自己的 14 天清除，不屬於本 change。兩者共用 `config.KEEP_DAYS`。

## Goals / Non-Goals

**Goals:** 不再使用的工作會自動消失；絕不刪除正在排隊、執行或剛被使用的工作；清除失敗不影響切片。

**Non-Goals:** 限制總容量；在期限內就釋放空間；保證到期當下立刻刪除。

## Decisions

### D1：放在 agent，不放在 Launcher

只有 agent 知道佇列與 `_pending_jobs` 的內容。Launcher 從外部刪除會與執行中的工作競爭。Launcher 的一次性清除能這樣做，是因為它在 agent 啟動之前執行。

### D2：最後使用時間記在工作資料夾的 mtime

最後使用時間取資料夾與 `status.json` 的 mtime 較新者。每次收到帶有工作編號的請求時，更新該資料夾的 mtime；同一個工作 10 分鐘內最多更新一次，避免輪詢狀態時不斷寫入。

- 在一個地方處理三組路由（依請求路徑取出編號的 middleware），不在每個端點各加一行，之後新增端點也不會漏掉。
- middleware 在端點之前執行，不能依賴端點的檢查。取出的編號必須先符合工作編號格式（`JOB_ID_RE`）才可組成路徑，否則 `..%5C` 這類編號在 Windows 上會指到 `JOBS_DIR` 以外。格式不符時不更新，請求照常交給端點處理。
- 更新 mtime 失敗時只記 WARNING，不影響該請求。
- `POST /api/v2/boolean` 的 `parent_job_id` 在表單裡，middleware 看不到。由該端點呼叫同一個更新函式，規則相同。
- 只更新已存在的資料夾，不可因此建立資料夾：`job_exists()` 以資料夾是否存在為準。
- 替代方案：寫入 `status.json` 新欄位。不採用，會與更新狀態的寫入互相覆蓋。
- 替代方案：讀取檔案的 atime。不採用，部分系統停用 atime。

### D3：哪些工作不刪

下列任一成立就跳過，下一輪再看：

- 編號在引擎佇列的執行中或等待中（`EngineJobQueue.snapshot()`）；
- `status.json` 是 `pending` 或 `processing`，且編號不在 `_pending_jobs`；
- 最後使用時間在期限內，或在未來（時鐘被調整過）。

`_pending_jobs` 內的工作使用既有的 `last_access` 判斷閒置，且資料夾也必須到期才移除。`last_access` 是 monotonic 時間，不可與 mtime 直接比較。移除時先將資料夾改名（D4），成功後才移除記憶體項目與暫存檔；沒有資料夾的直接移除後兩者。改名失敗時三者都保留，下一輪再試。若先移除記憶體項目，改名失敗就會留下一半的工作：`execute` 會回 `JOB_ALREADY_EXECUTED`，狀態是 `pending` 的還會被當成已送出而一直跳過，直到重啟。

沒有 `status.json` 或內容損毀的資料夾，只看資料夾的 mtime。名稱不符合工作編號格式的項目一律不動，`.trash-*` 除外（D4）。

布林運算不經過引擎佇列，執行中靠 `processing` 狀態保護。目前過程中拋出例外時狀態不會更新，工作會停在 `processing`，要到重啟後才能清除。本 change 讓該端點在例外時寫入 `failed`，回給呼叫端的錯誤不變。

一鍵處理的每個模型各有一個工作，其資料夾在位置送達時建立。若該請求隨後被拒絕，或等待時間已過，就沒有任何東西會執行它，資料夾會停在 `pending`。本 change 在這兩種情況把該工作標為 `failed`。被取消的工作由佇列標為 `failed`（`JOB_CANCELLED`），之後照一般規則到期。

### D4：先改名再刪除

在事件迴圈中，檢查、改名（`<job_id>` → `.trash-<job_id>`）與移除記憶體項目之間不得 `await`，之後才在執行緒中刪除整個資料夾。

- 改名後該編號立刻變成不存在，請求不會讀到刪到一半的工作。
- `.` 不是合法的工作編號字元，與 `.pending_spool` 相同，不會衝突。
- Windows 上有檔案被開啟時改名會失敗：記 WARNING 並保留，下一輪再試。
- 刪除失敗而留下的 `.trash-*`，在下一輪開頭先清除。

### D5：啟動 60 秒後執行第一次，之後每 6 小時一次

延後是為了不和啟動時的模組載入、使用者的第一次操作搶磁碟。期限以天計，不需要更密集。電腦睡眠造成的延遲可以接受。

### D6：設定與預設值

預設 14 天（2026-12-24 決定），讓客戶較晚回報問題時仍找得到工作資料。`docs/single-node-cloud/operations.md` 的 7 天是雲端部署的規劃，不適用於客戶電腦上的 agent。

| 情況 | 期限 |
|---|---|
| 設定了 `AGENT_JOB_RETENTION_HOURS`（正數） | 該時數 |
| 設為 `0` | 停用 |
| 未設定或無法解析，且有 `BUNDLE_JOBS_DIR` | 336 小時（14 天） |
| 未設定或無法解析，且沒有 `BUNDLE_JOBS_DIR` | 停用 |

負數、`nan` 與 `inf` 視為無法解析。

## Risks / Trade-offs

- **DS-Online 分頁開著超過 14 天** → 記住的舊工作可能已刪除。切片遇到 404 會自動重建一次；其他操作顯示「找不到這次處理的資料，請重新執行一次」。
- **14 天內仍可能累積很多** → 用量大或模型大時可能達 10 GB 以上。上線後若有回報，再加總容量上限。
- **系統時鐘往後跳** → 工作會提早到期。只影響暫存資料，接受。
- **客戶回報問題時工作已刪除** → 14 天內可取得；需要更久時以環境變數延長。

## Migration Plan

隨 agent 出貨即生效，不需轉換資料。第一次執行會刪除既有的到期工作。要停用時設定 `AGENT_JOB_RETENTION_HOURS=0`。

## Open Questions

無。總容量上限已決定第一版不做（2026-12-24），見 Risks。
