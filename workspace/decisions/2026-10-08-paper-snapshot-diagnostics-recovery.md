# Paper 快照診斷發布與保留 Gate 的對帳

Owner 在 2026-10-08 私人 Thread 明確要求部署快照診斷並恢復原 Paper，並在
得知普通 Recovery Gate 會先擋住 verify 的對帳後，確認納入 Host 有界修正。
選定方案是保留 Gate 完成證據查核，再走既有人工授權的 Gate 清除及原子發布；
未選擇只部署診斷並保持暫停。此決定不授予新策略、商品、Session、風險上限或 Live。

沿用已合併 PR #63 的 Runtime Source `dbe1669b2c231b6d4971959941b633218b817686`
及已驗證映像 `sha256:df815f2dde677e55ae17f232fd2f5b65180b7b64e334cbd3cb7705ea560c25fd`。
新增工作只修改 Host 恢復控制，不重建相同 Runtime。新的正式 Release 為
`paper-snapshot-diagnostics-20261008-r1`，沿用既有五策略 Program、各策略版本、
資料與 Signal／Entry／Exit、日夜盤範圍、硬上限、Context 有效期及 Simulation 隔離。

受影響鏈為 Broker 快照診斷 → Go terminal Operation Log／SQLite → Host CloudWatch
投影，以及 Host verify → 真實零部位／零活動與未知掛單 → canonical Portfolio
reconcile → 正式 Gate 清除 → exact image／Context／Program 原子切換 → 原三條
交易 timers 與獨立 review timer → 實際 service 結果。舊錯誤紀錄不回填。

`verify` 現在只產生安全查核結果：必須維持所有交易 timers 暫停，保留包括本模組
恢復意圖在內的任何 Gate，不清除、覆寫或建立 Gate，不啟用／停用 timers。
Gate 只能是有界 regular file；查核期間內容、檔案身分、修改時間、服務或綁定改變，
或最後快照過期時拒絕成功。網路查詢不持有降低風險的 safety lock。存在 Gate 時
`safe_for_resume=false`，即使快照與對帳皆成功。

`resume` 的既有嚴格行為不變：只能回收自身未被安全流程碰觸且綁定相同的中斷意圖，
不能清除一般 Safety Gate。一般 Gate 仍由既有 `runtime-complete-recovery` 在新的
零曝險與 canonical 對帳成功後，依本次 Owner 恢復授權清除；不以先清 Gate 繞過查核。
此處取代 2026-10-01 恢復決策中 verify 可回收本模組中斷意圖的細節，其他邊界不變。

驗證採既有範圍內的有界修復：目標失敗回歸、並行／異常／秘密邊界、獨立檢視與
Linux CI；Host 包經 Owner SSO 的 CloudFormation change set，僅更新 bundle 參數。
正式切版前在原綁定下完成 verify；新版以既有 paused-repair／維護時窗入口進行同
Runtime 無委託演練、對帳、timer 恢復及失敗回滾，不補送錯過的進場。原版因安全
事件已暫停，若安全證據再失敗則保持暫停；未觀察的成交與完整交易週期明示未完成。
