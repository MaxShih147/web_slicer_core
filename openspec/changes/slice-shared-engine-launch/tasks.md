## 1. 共用啟動程式

- [x] 1.1 測試：逐行讀取的正常結束、沒有輸出被終止並保留輸出、持續輸出不被終止、總時間上限、呼叫端被取消、關閉時第二次取消仍保留 stderr、額外環境變數
- [x] 1.2 `run_prusa_cli` 的 `read_stdout`／`stall_timeout_sec`／`env`，以及單一結束程式
- [x] 1.3 `EngineTimeoutError.stalled`

## 2. 切片改用共用啟動程式

- [x] 2.1 測試：`run_slicing` 經由 `run_prusa_cli`、沒有輸出被終止時留下 `stderr.log`、被取消時終止引擎
- [x] 2.2 `run_slicing` 改用 `run_prusa_cli`，刪除自己的啟動與監看程式
- [x] 2.3 舊測試的「當機通報」攔截點改到 `agent.sla_operations`

## 3. 服務停止

- [x] 3.1 `agent.main.main()` 帶 `timeout_graceful_shutdown=3`
- [ ] 3.2 Launcher 啟動 agent 的命令列加 `--timeout-graceful-shutdown 3`（Bundle-Launcher repo，待確認）

## 4. 驗收

- [x] 4.1 `pytest agent` 全套：1,916 通過，2 個既有紅燈與本 change 無關（`test_boolean_numpy_io`、`test_load_trimesh`）
- [x] 4.2 真實程序新舊對照（Mac M3，安裝版引擎與 kuroshio 12-16 版，8 mm 球 320 層）：兩個引擎的切片檔每一層相同；沒有輸出被終止後有 `stderr.log`；帶 3 秒寬限停止服務後沒有留下引擎
- [ ] 4.3 重新打包 Local Agent 後在安裝版驗收
- [ ] 4.4 Windows
