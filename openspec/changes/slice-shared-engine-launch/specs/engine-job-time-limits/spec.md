## ADDED Requirements

### Requirement: 切片與其他引擎工作共用同一段啟動與結束程式

切片 SHALL 經由與支撐、抽殼相同的啟動函式啟動引擎。不論使用哪一個切片引擎，啟動方式 MUST 相同。

引擎因為逾時、連續沒有輸出、或呼叫端被取消而被終止時：

- 系統 MUST NOT 留下仍在執行的引擎程序。
- 系統 SHALL 把引擎到那一刻為止的 stderr 寫進 job 資料夾的 `stderr.log`。
- 因為時限被終止時，`stderr.log` 的最後 SHALL 有一行說明終止原因與秒數。

#### Scenario: 切片引擎沒有輸出而被終止
- **WHEN** 切片引擎連續超過上限沒有任何 stdout 輸出
- **THEN** 引擎被終止，job 為 `FAILED`、`error_code` 為 `JOB_TIMEOUT`，`stderr.log` 含引擎先前的 stderr 與一行終止說明

#### Scenario: 切片進行中服務停止
- **WHEN** agent 在切片進行中收到停止訊號，且寬限時間已過
- **THEN** 切片引擎被終止，`stderr.log` 含引擎先前的 stderr，agent 結束後沒有留下引擎程序

#### Scenario: 切片結果不受影響
- **WHEN** 同一個模型與同一組參數在改動前後各切一次
- **THEN** 切片檔的每一層相同
