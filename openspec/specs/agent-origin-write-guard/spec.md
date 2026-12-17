# agent-origin-write-guard Specification

## Purpose

切片 agent 對 `/api/` 請求（讀取與寫入）的 Origin 白名單閘道，本閘道不設大小上限。

## Requirements

### Requirement: 寫入路徑 Origin 閘道

系統 SHALL 以 middleware（或同等請求前置層）對 URL path 以 `/api/` 開頭的 HTTP 請求套用 Origin 閘道，不分方法（讀取與寫入都套用；能力名稱沿用「寫入閘道」）。

閘道使用的允許 Origin 集合 MUST 與 CORS allowlist 為同一真值（含硬編碼之 SlicerGo Dental／正式 dsonline host，以及環境變數 `CORS_ALLOWED_ORIGINS` 合併後的項目）。MUST NOT 維護第二份獨立白名單。

當 `ENABLE_CORS` 為關閉時，系統 MAY 略過本 Origin 閘道（與開發用關閉 CORS 一致）。

#### Scenario: 白名單 Origin 寫入放行

- **WHEN** 客戶端對 `/api/` 寫入路徑發出寫入方法，且 `Origin` 屬於 CORS allowlist
- **THEN** 系統 MUST NOT 僅因 Origin 檢查而回傳 403
- **AND** 請求 MUST 進入既有 handler 處理

#### Scenario: 偽造 Origin 寫入拒絕且無副作用

- **WHEN** 客戶端對 `/api/` 寫入路徑發出寫入方法，且帶有不在 CORS allowlist 的 `Origin`
- **THEN** 系統 MUST 回傳 HTTP 403
- **AND** 回應 MUST 為結構化錯誤，`code` 為 `ORIGIN_FORBIDDEN`，`retryable` 為 false
- **AND** 系統 MUST NOT 建立新 job、MUST NOT 將上傳內容寫入 job／工作目錄

#### Scenario: 無 Origin 寫入放行

- **WHEN** 客戶端對 `/api/` 寫入路徑發出寫入方法，且請求未帶 `Origin` header（或缺席／空）
- **THEN** 系統 MUST NOT 因 Origin 閘道回傳 403
- **AND** 請求 MUST 進入既有 handler（本機腳本路徑）

#### Scenario: 偽造 Origin 讀取拒絕

- **WHEN** 客戶端對 `/api/` 路徑發出 `GET`（含 `/api/health`），且帶有不在 CORS allowlist 的 `Origin`
- **THEN** 系統 MUST 回傳 HTTP 403，`code` 為 `ORIGIN_FORBIDDEN`
- **AND** 回應 MUST NOT 含 handler 的資料

#### Scenario: 無 Origin 或白名單 Origin 讀取放行

- **WHEN** 客戶端對 `/api/` 路徑發出 `GET`，未帶 `Origin` 或 `Origin` 屬於 CORS allowlist
- **THEN** 系統 MUST NOT 因 Origin 閘道回傳 403

#### Scenario: 非 /api/ 路徑不受寫入 Origin 閘道限制

- **WHEN** 客戶端對非 `/api/` 前綴路徑發出寫入方法，即使 `Origin` 不在白名單
- **THEN** 系統 MUST NOT 因本寫入 Origin 閘道回傳 403

#### Scenario: CORS_ALLOWED_ORIGINS 內的 localhost 寫入放行

- **WHEN** 環境已將 `http://localhost:5173`（或同等 localhost Origin）併入 CORS allowlist，且客戶端以此 `Origin` 對 `/api/` 發出寫入
- **THEN** 系統 MUST NOT 因 Origin 閘道回傳 403
- **AND** 請求 MUST 進入既有 handler

### Requirement: 拒絕回應可被該來源讀取

閘道的 403 `ORIGIN_FORBIDDEN` 回應 MUST 帶 `Access-Control-Allow-Origin`（值為該請求的 `Origin`）與 `Vary: Origin`，讓被拒絕的網頁讀得到拒絕原因；否則瀏覽器會擋下回應，網頁只看到與「agent 沒有執行」相同的網路錯誤。來自不在 allowlist 的 `Origin` 的 CORS preflight（`OPTIONS` 且帶 `Access-Control-Request-Method`）MUST 回 200 並允許其要求的方法與標頭，讓後續請求得以收到 403。被拒絕的來源 MUST NOT 因此讀到任何 handler 的資料。

#### Scenario: 被拒絕的網頁讀得到原因

- **WHEN** 不在 allowlist 的 `Origin` 對 `/api/` 發出讀取或寫入
- **THEN** 403 回應的 `Access-Control-Allow-Origin` MUST 等於該 `Origin`

#### Scenario: 被拒絕來源的 preflight

- **WHEN** 不在 allowlist 的 `Origin` 對 `/api/` 發出 preflight
- **THEN** 系統 MUST 回 200，並帶該 `Origin` 的 CORS 標頭與其要求的方法、標頭

### Requirement: 閘道不設大小上限

本閘道 MUST NOT 依請求大小拒絕寫入。產品上限尚未決定；先前的 550 MiB 上限會擋下後端可能處理得了的大模型，已移除。Endpoint 自己的上限（例如 `/prz/parse` 的 500 MB）不受影響。

#### Scenario: Content-Length 很大仍放行

- **WHEN** 白名單 `Origin` 對 `/api/` 發出寫入，且 `Content-Length` 大於 `550 * 1024 * 1024`
- **THEN** 本閘道 MUST NOT 回傳 HTTP 413

### Requirement: 與 local-library Origin 規則之差異

本能力對「無 Origin」的行為 MUST 為放行。實作與文件 MUST NOT 將 `local-library-service` 的「無 Origin → 403」行為套用到本切片 agent。

#### Scenario: 文件與測試鎖定無 Origin 放行

- **WHEN** 審查本能力之規格、設計或測試
- **THEN** MUST 存在明確案例：無 `Origin` 的 `/api/` 寫入不被本閘道以 403 拒絕
