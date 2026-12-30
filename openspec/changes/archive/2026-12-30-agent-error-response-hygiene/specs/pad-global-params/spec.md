# Spec Delta

## MODIFIED Requirements

### Requirement: 引擎既有交叉驗證規則須於契約文件揭露

系統 SHALL NOT 在 API 層複製引擎的跨欄位驗證邏輯。系統 SHALL 讓 API 使用者
可從契約文件查閱到引擎會拒絕的參數組合條件。

#### Scenario: 底墊外擴與斜度組合不合法

- **WHEN** 使用者送出的 `pad_brim_size`／`pad_wall_thickness`／`pad_wall_height`／
  `pad_wall_slope` 組合觸發引擎 `PadConfig::validate()` 的拒絕條件
- **THEN** 系統 SHALL 將該組合原樣送給引擎（不在 API 層預先攔截）
- **AND** `/execute` SHALL 以 `PAD_CONFIG_INVALID` 告知 API 使用者參數組合不合法
- **AND** 引擎的錯誤訊息原文 SHALL 保存在使用者的電腦上，能以回應的 `traceId` 找到，
  且 MUST NOT 放進 API 回應
- **AND** 本 change SHALL NOT 為此新增或修改任何錯誤分類邏輯——分類器的
  對照表補完屬獨立 change 範圍

#### Scenario: 底座安全距離小於底墊間隙

- **WHEN** zero-elevation 啟用且 `support_base_safety_distance` 小於 `pad_object_gap`
- **THEN** 系統 SHALL 將該組合原樣送給引擎
- **AND** 引擎 SHALL 回傳「'Support base safety distance' 必須大於 'Pad object gap'」
  類型的驗證錯誤

#### Scenario: 契約文件記載兩條交叉驗證規則

- **WHEN** 前端人員或 API 使用者查閱 `api/slicing_core.md`
- **THEN** 該文件 SHALL 記載上述兩條組合條件
- **AND** SHALL 說明這些條件由引擎在切片階段檢查，不在 API 驗證階段回報
