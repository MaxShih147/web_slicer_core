## ADDED Requirements

### Requirement: 傾斜的導板仍須辨識導孔

`drill_cylinders_for_keepout()` 判斷符合尺寸、長寬比與掃描線條件的端面時，端面法向符合下列任一項 SHALL 視為導孔：
- 與 Z 軸的夾角在容許角度內；
- 與導板鑽孔方向的夾角在容許角度內。

夾角不分正反向。兩者使用同一個容許角度（`axis_tolerance`，預設 0.9，約 25.84°）。鑽孔方向 SHALL 由模型形狀算出，不受擺放角度影響。

#### Scenario: 傾斜超過容許角度
- **WHEN** 導板擺正後再傾斜 30°
- **THEN** 與鑽孔方向夾角在容許角度內的導孔端面 SHALL 被找到

#### Scenario: 側面的圓形開口
- **WHEN** 端面法向與 Z 軸、與鑽孔方向的夾角都超過容許角度
- **THEN** 該端面 SHALL NOT 視為導孔

#### Scenario: 原本找得到的導孔
- **WHEN** 端面法向與 Z 軸的夾角在容許角度內
- **THEN** 不論鑽孔方向為何，該端面 SHALL 視為導孔

### Requirement: 現有方法找不到鑽孔方向時按面積投票

沒有端面通過自動擺放的導孔判斷時，系統 SHALL 從通過尺寸、長寬比與掃描線條件的端面中，選出夾角在容許角度內的端面總面積最大的方向，作為鑽孔方向。沒有任何候選端面時 SHALL 回傳空清單，且支撐產生 SHALL 照常完成。

#### Scenario: 孔口有缺口的傾斜導板
- **WHEN** 傾斜 27° 的導板沒有端面通過自動擺放的導孔判斷，但有端面通過尺寸、長寬比與掃描線條件
- **THEN** 系統 SHALL 以面積投票決定鑽孔方向，並找出與該方向夾角在容許角度內的導孔

#### Scenario: 沒有候選端面
- **WHEN** 模型沒有任何端面通過尺寸、長寬比與掃描線條件
- **THEN** SHALL 回傳空清單，且不得拋出例外

### Requirement: 傾斜的導孔不得留下支撐頭

`support_avoid_guide_holes` 開啟時，已辨識導孔的孔壁及其邊界距離（`support_guide_hole_margin`）內 SHALL NOT 留下自動產生的支撐頭，不論導板的傾斜角度。

#### Scenario: 傾斜的雙孔導板
- **WHEN** 對擺正後再傾斜 27° 的雙孔導板，以預設參數自動產生支撐
- **THEN** 兩個導孔的孔壁 0.5 mm 內 SHALL 沒有支撐頭

### Requirement: 工作紀錄標明鑽孔方向的來源

執行導孔避讓時，工作紀錄的 `guide_hole_keepout` SHALL 包含欄位 `drill_axis_source`，值為 `edges`（自動擺放的導孔判斷）、`area_vote`（面積投票）或 `none`（沒有候選端面）。

#### Scenario: 以面積投票決定方向的工作
- **WHEN** 避讓執行完成，鑽孔方向由面積投票決定
- **THEN** `config.json` 的 `guide_hole_keepout.drill_axis_source` SHALL 為 `area_vote`
