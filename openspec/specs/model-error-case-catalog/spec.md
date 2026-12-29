# model-error-case-catalog Specification

## Purpose

定義模型功能錯誤案例的唯一清單、清單在不同切片引擎上的使用方式，以及改前改後對照表的產生方式。目標是讓每個錯誤案例都能自動重現與比對。

## Requirements

### Requirement: 錯誤案例清單

系統 SHALL 以 `agent/tests/data/model_error_cases.json` 作為模型功能錯誤案例的唯一清單。每筆 MUST 記錄觸發方式、適用引擎、目前結果、預期結果與狀態。

清單 MUST 涵蓋本次要修改的後端項目，以及已完善的後端項目。測試模型 MUST 由程式產生，MUST NOT 使用 `test-models/`。

#### Scenario: 記錄修改前的結果
- **WHEN** 在尚未修改的程式上執行案例測試
- **THEN** 所有狀態為 `baseline` 的案例與 `current` 相符
- **AND** 測試全部通過

#### Scenario: 切換一筆案例
- **WHEN** 開發者把一筆案例改為 `done`，但尚未修改程式
- **THEN** 該案例的測試 MUST 失敗，並顯示預期值與實際值

#### Scenario: 模擬案例有標記
- **WHEN** 一筆案例以替換內部步驟的方式觸發
- **THEN** 其 `trigger` MUST 為 `stub`
- **AND** 報告 MUST NOT 將它列為真實觸發

### Requirement: 兩個引擎使用同一份清單

案例測試 SHALL 能以 `SLICER_ENGINE_BIN` 選擇引擎，並對 Prusa 與 Kuroshio 使用同一份清單。找不到引擎時 MUST 標示為略過，MUST NOT 計為通過。

#### Scenario: 分別執行兩個引擎
- **WHEN** 開發者依序以兩個引擎執行案例測試
- **THEN** 每個引擎各產生一份結果，並記錄引擎版本

### Requirement: 改前改後對照表

系統 SHALL 能由案例清單與實際執行結果產生對照表，逐項列出觸發方式、修改前結果、修改後結果。

#### Scenario: 產生對照表
- **WHEN** 開發者執行對照表工具
- **THEN** 每筆案例都有一列
- **AND** 修改後結果 MUST 來自實際執行，MUST NOT 只抄寫預期值
