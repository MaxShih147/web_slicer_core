## REMOVED Requirements

### Requirement: 支撐生成引擎逾時須終止並以 SUPPORT_GENERATION_FAILED 回報

**Reason**: 上限從 120 秒改成 300 秒，代碼改成 `JOB_TIMEOUT`，而且抽殼與切片也有了上限。
**Migration**: 見 `engine-job-time-limits` 的「佇列工作超過時間上限須終止並以 JOB_TIMEOUT 回報」。終止、回收、log、不誤報當機、釋放佇列的規則原樣搬過去。
