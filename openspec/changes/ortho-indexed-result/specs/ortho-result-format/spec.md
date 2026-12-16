## ADDED Requirements

### Requirement: 牙模一鍵處理的結果以兩張表保存

ortho pipeline SHALL 把結果存成 `ortho_result.imesh`，並在 `/api/health` 的 `capabilities` 列出 `ortho_result_indexed_v1`。

#### Scenario: 新版畫面
- **WHEN** 工作完成後請求 `GET /api/jobs/{job_id}/ortho_result.imesh`
- **THEN** 回覆兩張表，三角形與 STL 路徑相同

#### Scenario: 舊版畫面
- **WHEN** 工作完成後請求 `GET /api/jobs/{job_id}/ortho_result.stl`
- **THEN** 回覆由兩張表轉出的 binary STL，大小為 84 + 50 × 三角形數

#### Scenario: 本變更前完成的工作
- **WHEN** 輸出資料夾只有 `ortho_result.stl`
- **THEN** `.stl` 照舊回覆，`.imesh` 回 `404 FILE_NOT_FOUND`

### Requirement: 整理後的模型不重複焊接

#### Scenario: 讀回整理後的模型
- **WHEN** 前置整理完成
- **THEN** 之後的步驟讀 `model_clean.imesh`，得到的頂點與三角形和讀 `model_clean.stl` 完全相同
