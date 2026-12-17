## ADDED Requirements

### Requirement: 整串一鍵處理是一個排隊工作

#### Scenario: 佔一個位置
- **WHEN** 整串有兩顆模型，另一個工作在整串開始後進入排隊
- **THEN** 另一個工作在兩顆模型都結束後才執行

#### Scenario: 等畫面回報位置
- **WHEN** 輪到一顆模型
- **THEN** 狀態為 `awaiting_placement`；收到 placement 後建立該模型自己的工作並開始

#### Scenario: 導板
- **WHEN** 項目的 `orient` 是 `surg_guide`
- **THEN** 角度在排隊位置內、以存放區的原始模型算出，並在狀態的 `rotationRad` 回報

#### Scenario: 設定
- **WHEN** placement 帶 `config`
- **THEN** 以「整串共用設定＋這顆的設定」執行，檢查規則與 `PUT /config` 相同

#### Scenario: 一顆失敗
- **WHEN** 一顆模型的 placement 被拒絕、被 skip，或處理失敗
- **THEN** 該項目 `failed`，下一顆繼續

#### Scenario: 畫面沒有回應
- **WHEN** 60 秒內沒有收到 placement
- **THEN** 該項目與其後的項目標記 `JOB_TIMEOUT`，整串結束並釋放排隊位置
