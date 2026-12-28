# ortho-indexed-result（後端）

執行清單 task 17 的後端部分。

## Why

`indexed-mesh-upload` 讓牙模上傳時不用焊接。但牙模一鍵處理內部還有兩次重複的焊接：

- 前置整理把模型寫成 `model_clean.stl`，下一行又讀回來，每個角落重新焊接一次。5M 口掃約 6 秒。
- 結果寫成 `ortho_result.stl`，畫面下載後再焊接一次。檔案是兩張表的 2.8 倍。

## What Changes

- `clean_input_for_manifold` 在 `model_clean.stl` 旁另寫 `model_clean.imesh`。pipeline 之後的步驟讀 `.imesh`（`backend_copy`）。STL 只給引擎鏤空用。
- 三條結果路徑（一般鏤空、U 型加肋、不鏤空）都把結果存成 `ortho_result.imesh`（`_write_ortho_result`；不鏤空是複製 `model_clean.imesh`）。
- 新增 `GET /api/jobs/{job_id}/ortho_result.imesh`。
- `GET /api/jobs/{job_id}/ortho_result.stl` 保留：磁碟上只有 `.imesh` 時，第一次請求當場轉出 STL。
- `/api/health` 的 `capabilities` 增加 `ortho_result_indexed_v1`。

## Non-goals

- 引擎直接讀兩張表（task 18）。
- 計算步驟與參數不變，結果的頂點與三角形不變。

## Impact

- 前端 change：DS-Online `one-click-orient-ortho-support-cleanup`。
- 舊畫面（不認得 `ortho_result_indexed_v1`）照舊請求 STL，結果相同，第一次請求多一次轉檔。
- 本變更前完成的工作只有 `ortho_result.stl`：`.stl` 照舊回覆，`.imesh` 回 404。
