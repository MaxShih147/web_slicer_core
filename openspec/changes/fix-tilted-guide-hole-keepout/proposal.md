## Why

手術導板的導孔必須淨空，鑽頭才能通過。後端會把落在孔壁上的支撐頭移開，但只處理端面接近水平的導孔：端面法向與 Z 軸夾角超過約 25.8°（`axis_tolerance=0.9`）就不算導孔。使用者擺正後再手動傾斜模型時，後端會漏掉導孔，支撐直接長進孔裡，而且沒有任何提示。

用 68 個真實導板量測，先擺正再往隨機方向傾斜：

- 傾斜 10°：3 個導板已有孔壁漏掉。同一個導板的各孔不平行，部分導孔會先超過門檻。
- 傾斜 27°、45°：68 個全部漏掉孔壁。

以一個雙孔導板實際產生支撐，落在孔上的支撐頭在傾斜 25°、27°、30° 時分別有 5、7、9 個，擺正時是 0 個。

（問題追蹤表 #10）

## What Changes

- 判斷端面是不是導孔時，除了現有的「接近 Z 軸」，再加上「接近導板本身的鑽孔方向」，符合其中一項即可。鑽孔方向從模型形狀算出，不受擺放角度影響。
- 鑽孔方向沿用自動擺放現有的判斷方法，不另外寫一套。
- 現有方法找不到鑽孔方向時，改由大小與形狀符合的端面按面積投票決定。
- 已擺正的導板，避讓結果不變。
- 工作紀錄（`config.json` 的 `guide_hole_keepout`）增加一欄，記錄鑽孔方向是怎麼決定的，方便追查漏掉的案例。

不在本 change：

- 支撐頭落在導孔朝下的端面（#9，已確認為正常現象）。
- 支撐頭落在內凹處（#8）。
- 部分觀察窗的邊框被當成導孔：擺正時本來就有的誤認，維持不變。
- 手動放置的支撐點：前端目前不要求避讓，維持不變。
- 自動擺放的結果與演算法。
- kuroshio 與 PrusaSlicer 引擎、DS-Online 前端。

## Capabilities

### New Capabilities

- `surgical-guide-hole-keepout`：哪些端面算導孔，以及傾斜後的導板如何維持避讓。

### Modified Capabilities

- `surgical-guide-keepout-performance`：「導板孔避讓與自動擺放結果不變」原本要求圓柱清單在任何姿態都不變，改為只約束已擺正的導板；另新增本 change 的執行時間要求。

## Impact

- `agent/auto_orient_surg_guide.py`：`drill_cylinders_for_keepout()` 的判斷條件與說明；新增 `find_drill_cylinders_for_keepout()`，同時回傳鑽孔方向的來源。
- `agent/sla_operations.py`：`keep_supports_out_of_guide_holes()` 的工作紀錄與註解。
- `agent/tests/test_guide_hole_keepout.py`：新增與更新測試。
- 兩種引擎都受惠，因為避讓在後端完成，與引擎無關。
- 偵測時間會增加，見 design 的 D3。
