# Go Paper 編排核心

Owner 在同一 Thread 明確選擇「全部集中到新的 Go 編排器」，並要求「重構的話，舊的就不必保留了」。此決定批准 Paper 編排層的實作、受影響驗證及依既有正式控制面的有界切換；不改策略、商品、Session、持倉／損失硬上限、Broker 唯一出口或 Live 權限。

完成對象是現行 Portfolio Paper 的排程、工作期限、恢復與結果追溯。Go 為唯一編排核心；Host 保有 OS、容器與已登錄外部能力的 Adapter，交易 Runtime 不取得 systemd、AWS、Secret 或 Docker 管理權限。AI 決策、每分鐘風控及獨立安全程序仍隔離，慢模型、日誌與通知不得阻塞取消、停損、歸零或對帳。

沿用現有 PortfolioRuntime、Risk、Broker、append-only SQLite ledger／pending intent、交易日曆及正式發布入口。擴充既有 Plan／觀察模型，不建立第二套交易狀態機或資料庫；舊日盤 Canary cycle 不能直接冒充 Portfolio 夜盤工作權限。歷史缺失保持 UNKNOWN，不重算後冒充原始訊號。

必要成果：

- 排程時間、期限、允許動作及 late wake 行為只有一份 Go 定義。過期進場不得補跑；重複喚醒不重複委託。
- 恢復入口重新核對 exact Release／image／Context／Program、真實 Simulation 部位與活動／未知委託、canonical reconcile、服務狀態及 Gate。正常到點喚醒與外來／安全動作分開核對；只有本次未被觸碰的恢復意圖可回收，不能移除未知 Gate。
- 日盤與夜盤保存原始已驗證訊號的必要內容與雜湊、具體 cash／資料不足／故障／Risk 拒絕原因。結果僅供觀察，不增授交易權限。
- CLI、Dashboard 與告警共用結果判讀，明確區分 code_fixed、control_plane_verified、runtime_started、full_cycle_completed；cash 不代表成交與持倉層已觀察。
- 每條被取代的舊編排、入口、設定、測試及生成器在同批刪除，只保留 Git 歷史；必要 SDK、隔離模型與外部能力 Adapter 保留唯一有效實作。不得把舊編排更名為 Adapter 而繼續作為第二套控制者。

驗證採 operational_release：各垂直切片先做真實呼叫入口的目標回歸，再集中完成受影響整合、私有 systemd／真 CLI／SQLite／SDK 替身故障注入、獨立安全檢視與最終 exact Runtime 無委託演練。覆蓋補觸發與正常到點競態、程序中斷、未知委託、綁定漂移、跨午夜、原因保真、慢 AI 不阻塞安全動作與回滾。正式日夜觸發及未來成交分開觀察，不製造交易來完成驗收。

開發期間現行 Paper 照常運行。正式切換前記錄 paper_was_active、完整 timer set 與綁定；若計畫性暫停，切版或回滾後同任務恢復原批准範圍，並確認 Paper／Broker healthy、正確 timer set enabled／active、Live stopped。安全終態不明時保持暫停。既有不可變映像可供回滾，不在目前 Repository 保留被取代的舊實作副本。

首次接管以固定 CloudFormation paired request 同時更新 Go Host 與已準備的 exact Runtime，成對 change set 必須 `execute-change-set --disable-rollback`。原因是 CloudFormation 自動回滾無法判別 Docker exec／Runtime mutation 是否仍在執行，不能覆蓋負責保留 Gate 與 pending 的新 Host。已知失敗由 Go 成對復原；未知結果先持久保留原請求、程序及容器身分，以正式 recover 查證後收尾，不盲目重送 create／admit／activate。啟用後的備份清理故障不構成切回舊版的依據，也不能使保護輪詢停止。

手動 safe-close 與日常 close-day 分開：前者承接原有完整歸零能力，透過原 Risk／Broker 及 append-only ledger 對兩個 lane 做固定 reduce-only 取消／退出／對帳，只有全數安全且原 producer 終止才退休自己的 Context；後者仍保留 Program 合法跨日持倉。此介面不增加策略、委託額度、進場或 Live 能力。
