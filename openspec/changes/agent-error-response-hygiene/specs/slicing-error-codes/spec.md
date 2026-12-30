# Spec Delta

## MODIFIED Requirements

### Requirement: 挖空與切割須攜帶引擎原始錯誤

`generate_hollow` 與 `cut` 失敗時，系統 SHALL 將引擎的原始 stderr 保存在使用者的電腦上，並能以回應的 `traceId` 找到。API 回應 MUST NOT 含引擎原文；回應中的固定訊息 MUST NOT 猜測失敗原因。

#### Scenario: 挖空失敗
- **WHEN** 挖空流程失敗且引擎 stderr 非空
- **THEN** 本機紀錄含引擎原文與回應的 `traceId`
- **AND** API 回應 MUST NOT 含引擎原文

#### Scenario: 切割失敗且引擎無輸出
- **WHEN** 切割失敗但引擎 stderr 為空
- **THEN** 回傳固定訊息
- **AND** 該訊息 MUST NOT 宣稱特定原因（如「切割高度超出範圍」）
