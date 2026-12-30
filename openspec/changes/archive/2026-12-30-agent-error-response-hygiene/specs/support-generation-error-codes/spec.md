# Spec Delta

## MODIFIED Requirements

### Requirement: 支撐生成須捕捉並保存 stdout 與 stderr

支撐生成流程 SHALL 完整捕捉切片引擎 CLI 的 `stdout` 與 `stderr`，兩者皆 MUST 落地為 log，並 MUST 一併提供給結果分類器。系統 MUST NOT 僅依賴 `stderr` 而丟棄 `stdout`。原始輸出 MUST 只保存在使用者的電腦上，MUST NOT 放進 API 回應。

#### Scenario: 同時保存兩個串流
- **WHEN** 系統執行 support-only CLI 命令並結束
- **THEN** `stdout` 與 `stderr` 的完整原文皆被寫入 job 的 log
- **AND** 分類器可讀取到兩個串流的內容

#### Scenario: 失敗時原始輸出可供除錯
- **WHEN** 支撐生成被歸因為 `SUPPORT_GENERATION_FAILED`
- **THEN** 該 job 的資料夾 MUST 包含原始的 `stdout` 與 `stderr` 內容，以及與回應相同的 `traceId`
- **AND** API 回應 MUST NOT 包含原始的 `stdout` 與 `stderr` 內容
