## ADDED Requirements

### Requirement: 後端宣告並接受 indexed mesh

`GET /api/health` SHALL 在 `capabilities` 列出 `indexed_mesh_v1`。列於 proposal 的模型入口 SHALL 同時接受 STL 與 `.imesh`。

#### Scenario: 同一模型兩種格式
- **WHEN** 同一模型分別以 STL 與 `.imesh` 送到同一入口
- **THEN** 回傳的結果相同

#### Scenario: 檔案損壞
- **WHEN** `.imesh` 的大小與表頭不符，或索引超出頂點數
- **THEN** 回 `422 INVALID_MODEL`，不進入計算

### Requirement: boolean 輸出跟隨 mesh_a

#### Scenario: 舊版畫面
- **WHEN** `mesh_a` 是 STL
- **THEN** `resultPath` 指向 `boolean.stl`，內容與本變更前相同

#### Scenario: 新版畫面
- **WHEN** `mesh_a` 是 `.imesh`
- **THEN** `resultPath` 指向 `boolean.imesh`

### Requirement: 引擎輸入維持 STL

#### Scenario: job 收到 .imesh
- **WHEN** `/slices/{id}/upload` 收到 `.imesh`
- **THEN** 引擎讀到的是由它轉出的 STL，後端的計算步驟讀 `.imesh`

#### Scenario: 同一 job 重新上傳 STL
- **WHEN** 已有 `.imesh` 的 job 再收到 STL
- **THEN** 舊的 `.imesh` 移除，不再使用
