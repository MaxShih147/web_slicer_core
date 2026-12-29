## ADDED Requirements

### Requirement: 模型以內容指紋保存

#### Scenario: 上傳
- **WHEN** `PUT /api/v2/models/{key}` 的檔案是合法的 `.imesh` 且 SHA-256 等於 `key`
- **THEN** 模型存入存放區；`POST /api/v2/models/missing` 不再列出這個鍵

#### Scenario: 內容與指紋不符
- **WHEN** 檔案的 SHA-256 不等於 `key`，或不是 `.imesh`
- **THEN** 回 `422 INVALID_MODEL`，存放區沒有留下檔案

#### Scenario: 鍵的格式
- **WHEN** 鍵不是 64 個小寫十六進位字元
- **THEN** 回 `400 VALIDATION_ERROR`

### Requirement: 工作以指紋與矩陣取得模型

#### Scenario: 單顆
- **WHEN** 工作以 `stored-models` 指定一顆模型與矩陣
- **THEN** 落地的 `model.imesh` 與上傳「已套用矩陣的模型」得到的檔案相同；`model.stl` 的頂點相同

#### Scenario: 多顆
- **WHEN** 指定多顆模型
- **THEN** `model.stl` 依清單順序含每顆模型的三角形

#### Scenario: 鏡射
- **WHEN** 矩陣的行列式為負
- **THEN** 每個三角形的後兩個頂點交換

#### Scenario: 指紋不存在
- **WHEN** 清單內有存放區沒有的鍵
- **THEN** 回 `404 MODEL_NOT_FOUND`，訊息列出缺的鍵

### Requirement: 清理

#### Scenario: 14 天沒有使用
- **WHEN** 模型 14 天內沒有被詢問或使用
- **THEN** 啟動時或每日清理時移除

### Requirement: 牙模一鍵處理的結果進存放區

#### Scenario: 完成
- **WHEN** 牙模流程完成且有 `ortho_result.imesh`
- **THEN** 結果在存放區內（與工作目錄的檔案是同一份），狀態回報 `orthoResultModel`

## REMOVED Requirements

### Requirement: 引用其他工作的檔案
**Reason**: `use-model-from` 沒有呼叫端，且以任意檔名讀其他工作的目錄。
**Migration**: 使用模型存放區。
