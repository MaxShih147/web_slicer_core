## 1. 引擎是否讀得懂兩張表

- [x] 1.1 測試：三個引擎都讀得懂才為真；引擎無法執行為假；`ENGINE_READS_TABLES` 優先
- [x] 1.2 `config.engines_read_tables()`

## 2. 模型落地

- [x] 2.1 測試：單顆只落地兩張表且內容等於上傳的檔案；多顆合成一份、三角形順序等於 STL；已落地的模型複製時保留副檔名；引擎讀不懂時與改動前相同
- [x] 2.2 `model_store.write_placed` 可把多顆模型寫成一份兩張表
- [x] 2.3 `_land_model` 與已落地模型的複製

## 3. 引擎的輸入檔

- [x] 3.1 測試：產生支撐、匯出支撐點、抽殼、切片的命令列以兩張表為輸入；有 STL 時仍給 STL
- [x] 3.2 `stl_io.engine_copy()`，五個命令列改用它
- [x] 3.3 牙模一鍵處理整理後的模型：引擎讀得懂時不寫 STL

## 4. 驗收

- [x] 4.1 `pytest agent` 全套：1,931 通過，2 個既有紅燈與本 change 無關（`test_boolean_numpy_io`、`test_load_trimesh`）
- [x] 4.2 真實程序新舊對照（Mac M3，安裝版 Python，kuroshio `feature/read-indexed-mesh`，HTTP 直接呼叫 API）：5.2M 產生支撐 5.89 → 4.88 秒、10M 11.9 → 9.21 秒、10M 切片 50.5 → 48.6 秒、三顆同盤切片 59.0 → 57.4 秒、5.6M 牙模一鍵處理 74.0 → 71.2 秒、匯出支撐點 5.32 → 4.29 秒；每一項結果逐位元相同
- [x] 4.3 引擎換回安裝版 Prusa：落地的檔案與結果和改動前相同
- [ ] 4.4 kuroshio 的 `feature/read-indexed-mesh` 合進 kuroshio 主線
- [ ] 4.5 真實瀏覽器操作一次（畫面沒有改動，尚未實測）
- [ ] 4.6 kuroshio devstack 的引擎切換環境
- [ ] 4.7 Windows
