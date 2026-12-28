# indexed-mesh-upload（後端）

## Why

畫面持有的模型是頂點表加索引表。送出前要攤平成 STL（每個三角形重寫三個角點），後端收到後再把角點合併回頂點。5M 三角形的導板：檔案 258 MB，後端讀入 7.7 秒，其中大部分是合併。

## What Changes

- 新格式 `.imesh`（版面見前端 repo `api/slicing_core.md`）。
- `GET /api/health` 回傳 `capabilities: ["indexed_mesh_v1"]`。
- `/boolean`、`/slices/{id}/upload`、`/confirm-model-type`、`/detect-boundary`、`/apply-boundary`、`/generate-base`、`/apply-boundary-and-base`、`/auto-orient` 接受 `.imesh`。
- `/boolean` 的輸出格式跟隨 `mesh_a`；新增 `GET /api/jobs/{job_id}/boolean.imesh`。
- job 收到 `.imesh` 時轉一份 STL 給引擎，`.imesh` 留給後端自己的計算步驟（避開導引孔、牙模清理）。

## Non-goals

- 引擎直接讀 `.imesh`。
- 停收 STL。舊版畫面繼續送 STL。

## Impact

需先於畫面上線，但順序錯也安全：畫面沒看到 capability 就送 STL。
