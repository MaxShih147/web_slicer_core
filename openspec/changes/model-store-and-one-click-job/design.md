# 設計

## D1 指紋是檔案的 SHA-256

鍵是 `.imesh` 檔案位元組的 SHA-256。上傳時後端邊寫邊算，不符就拒收（`INVALID_MODEL`），避免錯的鍵讓之後的工作拿到別的模型。

## D2 位置由後端套用，數字與畫面相同

矩陣是 three.js 的 `matrixWorld`（column-major 16 個數）。後端以 float64 照 `Vector3.applyMatrix4` 的運算順序計算，再轉 float32。行列式為負時交換每個三角形的後兩個頂點（與畫面的 `withOutwardWinding` 相同）。STL 的面法線照 three.js `STLExporter` 的算法（用未捨入的頂點）。實測落地的 `model.stl` 與畫面匯出的檔案逐位元相同。

## D3 落地在運算程序

10M 模型的兩張表 190 MB，寫出 STL 500 MB。在 `run_in_process` 內做，不佔服務主程序。

## D4 整串工作佔一個排隊位置

整串工作以 `EngineJobQueue.run()` 取得一個位置。每顆模型的支撐／牙模流程呼叫既有函式的未排隊版本（`__wrapped__`），並有自己的工作目錄與工作 ID，所以結果入口、錯誤碼、時間上限都與單顆流程相同。

## D5 位置由畫面回報

轉正後要落到平台、支撐抬升高度要看模型高度，這些邏輯只留在畫面。後端在每顆模型進入 `awaiting_placement` 後等畫面 60 秒；逾時視為畫面已離開，其餘模型直接標記失敗，釋放排隊位置。畫面處理失敗時以 skip 通知，後端不必等到逾時。

## D6 相容

舊畫面不會呼叫新入口，舊入口行為不變。新畫面以 `capabilities` 判斷。
