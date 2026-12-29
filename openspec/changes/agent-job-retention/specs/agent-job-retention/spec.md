## Purpose

讓 agent 自動刪除不再使用的工作資料夾，避免客戶電腦的磁碟用量持續增加，同時不影響排隊中、執行中或仍在使用的工作。

## ADDED Requirements

### Requirement: 刪除超過保留期限的工作

agent SHALL 在啟動 60 秒後，以及之後每 6 小時，刪除 `JOBS_DIR` 下最後使用時間超過保留期限的工作資料夾。刪除後，以該編號發出的請求 SHALL 與編號從未存在過時得到相同的錯誤（狀態查詢為 `JOB_NOT_FOUND`）。

#### Scenario: 到期的工作被刪除
- **WHEN** 一個已完成或失敗的工作超過 14 天沒有使用，且清除執行
- **THEN** 該工作的資料夾 SHALL 不再存在
- **AND** `GET /api/v2/slices/{job_id}` SHALL 回傳 `JOB_NOT_FOUND`

#### Scenario: 期限內的工作保留
- **WHEN** 一個工作在 14 天內使用過，且清除執行
- **THEN** 該工作的所有檔案 SHALL 保持不變

#### Scenario: 沒有狀態檔的舊資料夾
- **WHEN** 一個工作資料夾沒有 `status.json` 或內容損毀，且資料夾超過期限沒有變動
- **THEN** 該資料夾 SHALL 被刪除

### Requirement: 任何請求都算使用

agent 收到帶有工作編號的請求時，SHALL 更新該工作的最後使用時間，包含 `/api/v2/slices/{job_id}`、`/api/v2/auto-process/{job_id}` 與 `/api/jobs/{job_id}` 底下的所有路由，以及 `POST /api/v2/boolean` 的 `parent_job_id`。同一工作在 10 分鐘內 MAY 只更新一次。對不存在的工作發出請求 MUST NOT 建立資料夾。編號不符合工作編號格式時 MUST NOT 更新任何檔案或資料夾的時間。更新失敗 MUST NOT 影響該請求的結果。

#### Scenario: 下載結果延長保留
- **WHEN** 一個 13 天前完成的工作，今天被下載結果檔，兩天後清除執行
- **THEN** 該工作 SHALL 保留

#### Scenario: 查詢不存在的工作
- **WHEN** 以不存在的編號查詢狀態
- **THEN** 回應 SHALL 為 `JOB_NOT_FOUND`，且 `JOBS_DIR` 下 SHALL 不出現該編號的資料夾

#### Scenario: 編號指向工作資料夾以外
- **WHEN** 請求路徑的工作編號是 `..%5Csecret` 這類不符合格式的值
- **THEN** `JOBS_DIR` 以外的檔案與資料夾的時間 SHALL 保持不變

#### Scenario: 作為布林運算的上層工作
- **WHEN** 一個 13 天前最後使用的工作，今天作為 `parent_job_id` 送出布林運算，兩天後清除執行
- **THEN** 該工作 SHALL 保留

#### Scenario: 更新時間失敗
- **WHEN** 更新工作資料夾的時間時發生錯誤
- **THEN** 該請求 SHALL 得到與更新成功時相同的回應

### Requirement: 不刪除排隊中或執行中的工作

agent MUST NOT 刪除在引擎佇列中等待或執行的工作，也 MUST NOT 刪除狀態為 `pending` 或 `processing` 的已送出工作，不論最後使用時間為何。

#### Scenario: 執行中的工作
- **WHEN** 一個工作正在執行，其資料夾的時間早於期限，且清除執行
- **THEN** 該工作 SHALL 正常完成，結果 SHALL 可以取得

#### Scenario: 清除與新請求同時發生
- **WHEN** 清除正在刪除一個到期的工作，同時收到該工作的請求
- **THEN** 該請求 SHALL 得到完整的工作資料，或工作不存在的錯誤，MUST NOT 得到部分刪除的內容

#### Scenario: 布林運算中途發生例外
- **WHEN** 布林運算過程中發生例外
- **THEN** 該工作的狀態 SHALL 為 `failed`，到期後 SHALL 可以被清除
- **AND** 呼叫端收到的錯誤 SHALL 與改前相同

#### Scenario: 一鍵處理中沒有執行的模型
- **WHEN** 一鍵處理的模型位置請求在建立工作資料夾之後被拒絕，或等待時間已過
- **THEN** 該模型的工作狀態 SHALL 為 `failed`，到期後 SHALL 可以被清除

### Requirement: 閒置的 pending job 到期後移除

尚未執行、且閒置超過保留期限的 pending job，agent SHALL 移除其記憶體項目、暫存檔與工作資料夾（如有）。工作資料夾無法移除時，記憶體項目與暫存檔 SHALL 一併保留到下一輪。

#### Scenario: 產生支撐後不再使用
- **WHEN** 一個工作產生支撐後超過 14 天沒有任何請求，agent 期間沒有重啟，且清除執行
- **THEN** 該工作的資料夾、暫存檔與記憶體項目 SHALL 都不存在

#### Scenario: 閒置未到期
- **WHEN** 一個 pending job 閒置但未超過期限
- **THEN** 清除 SHALL 不動它，之後 `execute` SHALL 正常執行

#### Scenario: 資料夾無法移除
- **WHEN** 一個到期的 pending job 有檔案被其他程式開啟，且清除執行
- **THEN** 該工作的記憶體項目、暫存檔與資料夾 SHALL 都保留，之後 `execute` SHALL NOT 回傳 `JOB_ALREADY_EXECUTED`
- **AND** 檔案關閉後，若仍未使用，下一輪 SHALL 移除三者

### Requirement: 只處理工作資料夾

清除 SHALL 只刪除 `JOBS_DIR` 直接底下、名稱符合工作編號格式的資料夾，以及清除本身留下的暫存項目。MUST NOT 更動 `JOBS_DIR` 以外的任何檔案，包含檔案庫。

#### Scenario: 其他項目保留
- **WHEN** `JOBS_DIR` 下有 `.pending_spool`、`.model_store` 與名稱不符合編號格式的項目，且清除執行
- **THEN** 這些項目 SHALL 保持不變

### Requirement: 清除失敗不影響服務

刪除某個工作失敗時，agent SHALL 記 WARNING、繼續處理其他工作，並在下一輪重試。清除 MUST NOT 終止背景迴圈或影響請求處理。有刪除工作時，agent SHALL 記錄刪除的數量。

#### Scenario: 檔案被其他程式開啟
- **WHEN** 一個到期工作的檔案被其他程式開啟而無法刪除
- **THEN** 其他到期的工作 SHALL 仍被刪除，切片 SHALL 可正常使用
- **AND** 檔案關閉後的下一輪 SHALL 刪除該工作

### Requirement: 保留期限可以設定

環境變數 `AGENT_JOB_RETENTION_HOURS` 為正數時 SHALL 作為保留時數，為 `0` 時 SHALL 停用清除。負數、`nan` 與 `inf` SHALL 視為無法解析。未設定或無法解析時，有設定 `BUNDLE_JOBS_DIR` SHALL 使用 336 小時，沒有設定則 SHALL 停用清除。

#### Scenario: 打包版預設
- **WHEN** Launcher 啟動 agent 且未設定 `AGENT_JOB_RETENTION_HOURS`
- **THEN** 保留期限 SHALL 為 336 小時

#### Scenario: 從原始碼執行
- **WHEN** 開發者直接執行 agent，兩個環境變數都沒有設定
- **THEN** agent MUST NOT 刪除任何工作
