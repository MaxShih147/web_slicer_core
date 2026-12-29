# model-store-and-one-click-job（後端）

執行清單 task 8、9、10。前端 change：DS-Online `model-store-and-one-click-job`。

## Why

- 每個工作都重新接收同一顆模型的檔案。
- 牙模一鍵處理的結果傳給畫面後，切片時又被傳回來。
- 一鍵處理多顆模型時，每顆模型各自排隊，別的分頁的工作可以插在中間；導板轉正不在排隊內。

## What Changes

- 新增模型存放區（`JOBS_DIR/.model_store`）：以 `.imesh` 檔案的 SHA-256 為鍵。超過 14 天沒有被使用的模型，在啟動時與每天清一次。
- 新入口：`POST /api/v2/models/missing`、`PUT /api/v2/models/{key}`、`POST /api/v2/slices/{job_id}/stored-models`。`/confirm-model-type` 與 `/auto-orient` 可改帶 `model_key`＋`matrix`。
- 工作落地模型時，依矩陣算出世界座標的 `model.stl`（多顆依序合成一盤）與 `model.imesh`（單顆）。算法與 three.js 相同，結果與畫面匯出的檔案逐位元相同。
- 牙模一鍵處理完成時，結果的 `.imesh` 進存放區，狀態回報 `orthoResultModel`。
- 新入口 `POST /api/v2/auto-process`：整串一鍵處理是一個排隊工作。每顆模型：導板在此算角度 → 等畫面回報位置（60 秒）→ 以一般工作執行支撐或牙模流程。
- `capabilities` 加 `model_store_v1`、`auto_process_job_v1`。
- 移除 `POST /api/v2/slices/{job_id}/use-model-from/{source_job_id}`（沒有呼叫端）。

## Non-goals

- 存放區的大小上限（只有 14 天未使用的清理）。
- 服務重啟後接續進行中的整串工作。
- 舊入口（上傳檔案）不變，舊畫面可繼續使用。
