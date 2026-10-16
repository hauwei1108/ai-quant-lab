# 有界 Paper 安全恢復整批修復

Owner 於 2026-10-16 明確批准「好的 整批修復」，承接 Issue #82 與 PR #88 的四項已重現缺陷及聯合驗證方案。修復階段依 Owner 指示維持 Paper 暫停、Live 停止。

Owner 隨後在同一 Thread 詢問下午夜盤能否自動運行，得知排程仍暫停後明確指示「幫我啟用」。此指示取代本次修復期間的保持暫停要求，授權在既有五條安全線、受影響回歸、獨立檢視與同 exact Runtime 零委託演練成立後，透過正式 `paper-portfolio-recover` 的 verify／resume 恢復原批准範圍。恢復目標仍是 Release `paper-safety-20261016-26634aa5`、映像 `sha256:cb72d99b3fa1f11e85c57f155b033761b30088fe21e1dca7c096ac6658ac466c`、Context SHA-256 `bb27e0f890befc532e2399185d1739709ad6d94633e718f3a06f2ecd6efb6115` 與 Program SHA-256 `35576c5f3db2aa5f965c4f2f178d0615fdc2204b71edf5eb80f8cc31571bf96f`。只啟用原 Portfolio 的盤前決策、盤中決策與 tick 三個 timer；Legacy／Trial timers 保持停用，Live 保持停止。每次恢復均須重新核對真實 Simulation 零部位、零活動／未知委託、canonical reconcile、服務閒置、無未知 Gate 與精確綁定；任一安全線不成立就保持暫停。不延長 Context、不提高硬上限、不新增策略或 Session、不補跑錯過進場。歷史故障未定因與未觀察的完整交易週期仍須如實保留；啟用排程不代表夜盤已觸發或已成交。

受影響鏈為已接受決策 → Portfolio／Risk → Broker 狀態與不可變委託鏈 → SQLite pending／持倉 → 主／備平倉與對帳 → Host safety／service exit／告警／Dashboard → 隔日排程。沿用現有程式與 SDK 邊界替身，不新增商品、策略、Session、口數、Risk 上限、進場或 unknown 重送能力。

必要修復：

1. 本機帳本沒有日盤部位，也必須取得相符的真實券商快照／對帳後才能回報 flat；帳實不符保持未知，不猜測持倉歸屬。
2. 原平倉單只有經外部 Status／Reconcile 確認取消、零成交，且不可變 request／authorization 的 owner、方向、契約與單口限制相符，才可使用既有每 cycle 一次的 recovery-exit。使用新快照、新 Risk 與新 Authorization，先寫 durable intent 再提交。已使用的 recovery slot 不接管、不加第二個；只有原 durable pending 可對帳恢復。
3. 取消狀態與成交量／成交明細矛盾、缺少取消證據時一律 fail closed，保留 pending／ownership。正常零成交取消與正常成交競態仍可處理。
4. Host close／reconcile 都成功且無既有 Recovery Gate 時，完全不改 timers，保留原 active 或 Owner-paused。任一步失敗或既有 Gate 仍存在時嘗試建 Gate、停全部 Portfolio timers 並非零退出；Gate 寫入失敗不得跳過停 timers，不清除既有 Gate。

驗收包括原四項 red 反例轉綠及保護負例、accepted enter 經正式日盤入口到 EOD、資料庫 intent／成交後寫入失敗與重啟不重送、同一次故障的 Host／service／SQLite／Alert／Dashboard 與隔日 timer 終態。使用獨立覆核與同 exact image 的 AWS 零委託驗證；隔離 SDK 注入、真實唯讀依賴及未實測交易週期分開回報。

必要變更同批整合、建置與部署；不以換 Release ID 重試猜測性修正。恢復原已批准安全契約適用 `rules/experimental-paper-fast-path.md` 的有界修復分流，不提高權限。原 09:07 capture 根因仍為 UNKNOWN，不能用本批其他測試通過改寫為已定因。

建置沿用原已批准的 Shioaji 1.7.3，不在本次修復升級 SDK。上游套件移除後，唯一建置來源固定為既有正式 ARM64 image `sha256:623cfceb71b04d78d34afe0acb36647a3393866a51915b364feca1738f70de91` 的 wheelhouse，另以 `deploy/host-broker/wheelhouse.sha256` 驗證原始 PyYAML／Shioaji bytes，再以離線依賴解析核對版本。只複製這兩個套件，不沿用舊 Runtime 程式或狀態；該 immutable image 為仍生效的建置依賴，必須保留至正式 SDK 升級取代此來源。

恢復檢查及 Runtime 失敗投影沿用 Broker producer 已登錄的有限錯誤碼，保留 timeout、connection、authentication、permission、provider 分類；不得把它們遮蔽為通用錯誤。恢復檢查另外保留已登錄且去識別的 failure_stage、exception_type、failure_kind、有限範圍 elapsed_ms 與固定 provider_code，寫入既有操作日誌與安全結果；每個欄位重新驗證，拒絕原始 message、未知／巢狀 details、帳戶與秘密，不新增自動 retry、交易能力或恢復權限。此 Host 診斷修補不更換已驗證 Runtime 映像，也不能回推先前已遺失的供應商錯誤原因。故障必須先核對原因及證據缺口，後續成功只證明當次狀態；隔離反例只能證明對應程式路徑，不得冒充歷史故障重現。
