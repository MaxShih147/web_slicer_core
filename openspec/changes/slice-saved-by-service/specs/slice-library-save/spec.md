## ADDED Requirements

### Requirement: 保存頁面交付的存檔資料
本服務 SHALL 接受頁面為一個切片 job 交付的存檔資料並保存在 job 資料夾。`library_url` 不是這台電腦的位址時 SHALL 拒絕。

#### Scenario: 其他電腦的位址
- **WHEN** `library_url` 是 `http://example.com`
- **THEN** 回 `VALIDATION_ERROR`，不保存

#### Scenario: job 還在執行
- **WHEN** job 還沒完成時收到存檔資料
- **THEN** 保存並回 `librarySave.state = "waiting"`

### Requirement: 切片完成後存進 File Library
有存檔資料的切片 job 完成後，本服務 SHALL 打包 `.prz` 並寫進 File Library，帶上頁面給的防重複代號與頁面的 `Origin`。已經存好的 job SHALL NOT 再寫一次。

#### Scenario: 存成
- **WHEN** 切片完成且 File Library 接受寫入
- **THEN** `GET /api/v2/slices/{job_id}` 的 `librarySave` 是 `saved` 並帶 File Library 的記錄

#### Scenario: File Library 沒有啟動
- **WHEN** 切片完成時 File Library 沒有回應
- **THEN** job 仍是 `completed`，`librarySave.state` 是 `failed`

#### Scenario: 再存一次
- **WHEN** 對一個完成但沒有存成的 job 再呼叫入口（body 可為空）
- **THEN** 本服務存完才回覆，回覆帶結果

#### Scenario: 沒有存檔資料
- **WHEN** 切片完成而頁面沒有交付存檔資料
- **THEN** 本服務不寫 File Library，job 狀態沒有 `librarySave`
