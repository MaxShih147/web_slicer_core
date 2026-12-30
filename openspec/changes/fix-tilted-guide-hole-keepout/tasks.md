## 1. 準備

- [x] 1.1 在 repo 外建立量測腳本：68 個導板擺正後，以固定的隨機種子傾斜 0°、10°、27°、45°，記錄每個導板漏掉與多算的孔壁；先記下現況作為基準
- [x] 1.2 查明傾斜 27° 仍會漏掉的 3 個導板：2 個以面積投票解決（design D2），1 個漏掉的是觀察窗的邊框，不處理
- [x] 1.3 目視確認 `SurgicalGuideUNN-8` 與 `SurgicalGuideUNN-18-19-20` 傾斜時多算的端面，並記錄結論：都不是導孔

## 2. 實作

- [x] 2.1 `agent/auto_orient_surg_guide.py`：`drill_cylinders_for_keepout()` 找出鑽孔方向（D2），端面接近 Z 軸或鑽孔方向即保留（D1），現有方法找不到方向時按面積投票（D2）
- [x] 2.2 共用焊接、patch 與掃描線結果（D3）；不改變 `_is_drill_patch_by_edges()` 對自動擺放的判斷結果
- [x] 2.3 `agent/sla_operations.py`：工作紀錄加入 `drill_axis_source`，值為 `area_vote` 時寫一行 INFO
- [x] 2.4 更新 `drill_cylinders_for_keepout()` 的說明與相關註解：不再假設導板已經擺正

## 3. 測試與量測

- [x] 3.1 單元測試：接近 Z 軸、接近鑽孔方向、兩者都不符合、法向相反、面積投票、沒有候選端面；焊接與 patch 只執行一次；`drill_axis_source` 的三種值
- [x] 3.2 確認 `test_rejects_an_end_face_that_does_not_point_along_the_axis` 仍符合新規則，並更新其說明
- [x] 3.3 量測 5M 面模型變更前後的時間，寫入 `measurements.md`
- [x] 3.4 agent 既有測試全部通過，沒有新增失敗

## 4. 驗收

- [x] 4.1 68 個導板：擺正時圓柱清單與變更前相等；傾斜時原有圓柱都保留；以 design 用過的種子重跑，漏掉與多算的數量不高於 design 的表，且漏掉的都不是導孔；另以一組新的種子重跑，記錄結果
- [x] 4.2 自動擺放結果與變更前相等（68 個導板）
- [x] 4.3 以 kuroshio 與 PrusaSlicer 兩種引擎，對雙孔導板在 0°、25°、27°、30° 產生支撐：孔壁 0.5 mm 內沒有支撐頭，支撐頭總數與變更前相差不超過 5%
- [x] 4.4 靠面積投票找回的 2 個導板傾斜 27° 後產生支撐：擺正時找到的孔壁 0.5 mm 內沒有支撐頭
- [x] 4.5 DS-Online 手術導板模式：手動旋轉導板後按「自動生成支撐」，目視導孔內沒有支撐
- [x] 4.6 確認 repo 內沒有病患模型或姓名
- [x] 4.7 `npx openspec validate fix-tilted-guide-hole-keepout --strict` 通過
